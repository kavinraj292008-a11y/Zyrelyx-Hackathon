from __future__ import annotations

from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

try:
    from .agents import (
        generate_mediator_announcement,
        latest_unique_proposals,
        run_personal_agent_turn,
        score_proposals_privately,
        to_public_move,
    )
    from .firewall import enforce_privacy_firewall
    from .models import Proposal, RoomState, VenueCandidate
    from .tools import VenueGroundingService, ground_proposal
    from .vault_store import IsolatedVaultStore
except ImportError:
    from agents import (
        generate_mediator_announcement,
        latest_unique_proposals,
        run_personal_agent_turn,
        score_proposals_privately,
        to_public_move,
    )
    from firewall import enforce_privacy_firewall
    from models import Proposal, RoomState, VenueCandidate
    from tools import VenueGroundingService, ground_proposal
    from vault_store import IsolatedVaultStore


class NegotiationState(TypedDict):
    """Public graph state. Never stores SecretVault or PrivateScore objects."""

    room_id: str
    room_state: RoomState
    current_turn_index: int
    acceptances: dict[str, str]
    max_rounds: int
    final_summary: str


def build_negotiation_graph(
    store: IsolatedVaultStore,
    agent_llm: Any,
    mediator_llm: Any = None,
    venue_service: Optional[VenueGroundingService] = None,
) -> Any:
    """Compile the cyclic LangGraph negotiation loop with `store` isolated via closure."""
    effective_mediator_llm = mediator_llm if mediator_llm is not None else agent_llm
    effective_venue_service = venue_service if venue_service is not None else VenueGroundingService()
    venue_cache_by_topic: dict[str, list[VenueCandidate]] = {}

    def agent_turn(state: NegotiationState) -> dict[str, Any]:
        room_state = state["room_state"].model_copy(deep=True)
        participant_ids = room_state.participant_ids
        if not participant_ids:
            raise ValueError("RoomState.participant_ids must contain at least one participant.")

        turn_index = state["current_turn_index"]
        user_id = participant_ids[turn_index]
        acceptances = dict(state.get("acceptances", {}))

        # Grounding uses strictly public topic only (never passes private vaults or budgets).
        if room_state.topic not in venue_cache_by_topic:
            venue_cache_by_topic[room_state.topic] = effective_venue_service.search_venues(
                room_state.topic
            )
        grounded_venues = venue_cache_by_topic[room_state.topic]

        agent_move = run_personal_agent_turn(
            room_id=state["room_id"],
            user_id=user_id,
            public_room=room_state,
            store=store,
            llm=agent_llm,
            grounded_venues=grounded_venues,
        )
        if agent_move.proposal is not None:
            grounded_proposal = ground_proposal(agent_move.proposal, grounded_venues)
            agent_move = agent_move.model_copy(update={"proposal": grounded_proposal})

        owner_vault = store.get_vault(state["room_id"], user_id)
        safe_move, fw_event = enforce_privacy_firewall(agent_move, owner_vault, agent_llm)
        if fw_event is not None:
            room_state.leaks_blocked += 1
            room_state.firewall_events.append(fw_event)

        public_move = to_public_move(safe_move)
        room_state.public_transcript.append(public_move)

        if public_move.action in ("PROPOSE", "COUNTER") and public_move.proposal is not None:
            proposed = public_move.proposal.model_copy(deep=True)
            room_state.current_proposal = proposed
            room_state.proposal_history.append(proposed.model_copy(deep=True))
            acceptances = {user_id: proposed.proposal_id}
        elif public_move.action == "ACCEPT" and room_state.current_proposal is not None:
            acceptances[user_id] = room_state.current_proposal.proposal_id
        elif public_move.action == "REJECT":
            acceptances.pop(user_id, None)

        next_turn_index = (turn_index + 1) % len(participant_ids)
        if next_turn_index == 0:
            room_state.round_count += 1

        room_state.status = "negotiating"
        return {
            "room_state": room_state,
            "current_turn_index": next_turn_index,
            "acceptances": acceptances,
        }

    def route_after_turn(state: NegotiationState) -> str:
        room_state = state["room_state"]
        current = room_state.current_proposal
        participant_ids = room_state.participant_ids
        acceptances = state.get("acceptances", {})
        max_rounds = state.get("max_rounds", 6)

        if (
            current is not None
            and participant_ids
            and all(acceptances.get(uid) == current.proposal_id for uid in participant_ids)
        ):
            return "finalize_consensus"
        if room_state.round_count >= max_rounds:
            return "mediator_node"
        return "agent_turn"

    def finalize_consensus(state: NegotiationState) -> dict[str, Any]:
        room_state = state["room_state"].model_copy(deep=True)
        room_state.status = "consensus"
        proposal = room_state.current_proposal
        if proposal is not None:
            final_summary = (
                f"Unanimous consensus reached on '{proposal.title}' in {proposal.location} "
                f"(estimated cost: ₹{proposal.estimated_cost_per_person}/person, "
                f"type: {proposal.duration_type})."
            )
        else:
            final_summary = "Unanimous consensus reached."
        return {
            "room_state": room_state,
            "final_summary": final_summary,
        }

    def mediator_node(state: NegotiationState) -> dict[str, Any]:
        room_state = state["room_state"].model_copy(deep=True)
        room_state.status = "mediating"
        candidates = latest_unique_proposals(room_state.proposal_history, limit=3)
        winning_proposal: Optional[Proposal] = None

        if candidates and room_state.participant_ids:
            # Scores stay strictly local to mediator_node and never enter NegotiationState.
            scores_by_proposal: dict[str, list[int]] = {
                proposal.proposal_id: [] for proposal in candidates
            }
            for user_id in room_state.participant_ids:
                user_scores = score_proposals_privately(
                    room_id=state["room_id"],
                    user_id=user_id,
                    proposals=candidates,
                    store=store,
                    llm=effective_mediator_llm,
                )
                score_map = {item.proposal_id: item.score for item in user_scores}
                for proposal in candidates:
                    scores_by_proposal[proposal.proposal_id].append(
                        score_map[proposal.proposal_id]
                    )

            best_proposal = max(
                candidates,
                key=lambda proposal: (
                    min(scores_by_proposal[proposal.proposal_id]),
                    sum(scores_by_proposal[proposal.proposal_id])
                    / len(scores_by_proposal[proposal.proposal_id]),
                ),
            )
            if min(scores_by_proposal[best_proposal.proposal_id]) == 0:
                room_state.status = "deadlocked"
                winning_proposal = None
            else:
                winning_proposal = best_proposal.model_copy(deep=True)
                room_state.current_proposal = winning_proposal
                room_state.status = "consensus"
        else:
            room_state.status = "deadlocked"

        final_summary = generate_mediator_announcement(
            winning_proposal=winning_proposal,
            public_room=room_state,
            llm=effective_mediator_llm,
        )
        return {
            "room_state": room_state,
            "final_summary": final_summary,
        }

    builder = StateGraph(NegotiationState)
    builder.add_node("agent_turn", agent_turn)
    builder.add_node("finalize_consensus", finalize_consensus)
    builder.add_node("mediator_node", mediator_node)

    builder.add_edge(START, "agent_turn")
    builder.add_conditional_edges(
        "agent_turn",
        route_after_turn,
        {
            "finalize_consensus": "finalize_consensus",
            "mediator_node": "mediator_node",
            "agent_turn": "agent_turn",
        },
    )
    builder.add_edge("finalize_consensus", END)
    builder.add_edge("mediator_node", END)
    return builder.compile()
