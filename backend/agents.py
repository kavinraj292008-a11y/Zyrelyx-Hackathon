from __future__ import annotations

import json
import os
from typing import Any, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

try:
    from .models import (
        AgentMove,
        PrivateScore,
        PrivateScoreBatch,
        Proposal,
        PublicMove,
        RoomState,
        VenueCandidate,
    )
    from .vault_store import IsolatedVaultStore, build_agent_context
except ImportError:
    from models import (
        AgentMove,
        PrivateScore,
        PrivateScoreBatch,
        Proposal,
        PublicMove,
        RoomState,
        VenueCandidate,
    )
    from vault_store import IsolatedVaultStore, build_agent_context


def get_llm(
    model_name: Optional[str] = None,
    temperature: float = 0.3,
) -> ChatGoogleGenerativeAI:
    """Create a Gemini chat model client configured from environment variables."""
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key or api_key == "your_key_here":
        raise ValueError(
            "GOOGLE_API_KEY is not configured. Add a valid key to backend/.env before running live agents."
        )
    resolved_model = (model_name or os.getenv("GEMINI_MODEL") or "gemini-helium").strip()
    return ChatGoogleGenerativeAI(
        model=resolved_model,
        google_api_key=api_key,
        temperature=temperature,
    )


def latest_unique_proposals(proposals: list[Proposal], limit: int = 3) -> list[Proposal]:
    """Return up to the latest `limit` unique proposals ordered oldest to newest."""
    seen: set[str] = set()
    selected: list[Proposal] = []
    for proposal in reversed(proposals):
        if proposal.proposal_id in seen:
            continue
        seen.add(proposal.proposal_id)
        selected.append(proposal)
        if len(selected) >= limit:
            break
    selected.reverse()
    return selected


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return " ".join(part.strip() for part in parts if part.strip())
    return str(content).strip()


def run_personal_agent_turn(
    room_id: str,
    user_id: str,
    public_room: RoomState,
    store: IsolatedVaultStore,
    llm: ChatGoogleGenerativeAI,
    grounded_venues: Optional[list[VenueCandidate]] = None,
) -> AgentMove:
    """Run one isolated Personal Agent turn using only its owner's vault and the public board."""
    context = build_agent_context(room_id, user_id, public_room, store)
    next_round = public_room.round_count + 1
    display_name = str(context["my_private_vault"]["display_name"])

    system_prompt = (
        "You are a privacy-preserving Personal Agent negotiating a group plan on behalf of your owner.\n"
        "Rules:\n"
        "1. Represent your owner faithfully using ONLY my_private_vault and public_board.\n"
        "2. Reject or counter any proposal that exceeds max_budget_inr or violates any hard_dealbreaker.\n"
        "3. When public_board.current_proposal is null, use action='PROPOSE' and include a concrete proposal.\n"
        "4. When using action='COUNTER', include a realistic alternative proposal with a unique proposal_id "
        "and set proposed_by to your owner's user_id.\n"
        "5. Only use action='ACCEPT' if the current proposal satisfies every hard constraint in my_private_vault.\n"
        "6. NEVER reveal exact budget numbers, max_budget_inr, hard_dealbreaker wording, or secret_notes in "
        "public_message—give polite, natural public reasons instead.\n"
        "7. When Verified Venue Options are provided, prefer picking or adapting from those real places and costs.\n"
        "8. Set private_satisfaction_score (1-10) honestly for your owner; it is never shown publicly."
    )
    venues_section = ""
    if grounded_venues:
        venues_payload = [venue.model_dump(mode="json") for venue in grounded_venues]
        venues_section = (
            "Verified Venue Options (prefer picking or adapting from these real places):\n"
            f"{json.dumps(venues_payload, indent=2)}\n\n"
        )
    human_prompt = (
        f"Your turn metadata: round_number={next_round}, user_id={user_id!r}, "
        f"display_name={display_name!r}.\n"
        f"{venues_section}"
        f"Context JSON:\n{json.dumps(context, indent=2)}"
    )

    structured_llm = llm.with_structured_output(AgentMove, method="json_schema")
    raw_move = structured_llm.invoke(
        [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)]
    )
    move = raw_move if isinstance(raw_move, AgentMove) else AgentMove.model_validate(raw_move)
    return move.model_copy(
        update={
            "round_number": next_round,
            "user_id": user_id,
            "display_name": display_name,
        }
    )


def to_public_move(move: AgentMove) -> PublicMove:
    """Strip private_satisfaction_score before recording a move on the public board."""
    return PublicMove(
        round_number=move.round_number,
        user_id=move.user_id,
        display_name=move.display_name,
        action=move.action,
        public_message=move.public_message,
        proposal=move.proposal.model_copy(deep=True) if move.proposal is not None else None,
    )


def score_proposals_privately(
    room_id: str,
    user_id: str,
    proposals: list[Proposal],
    store: IsolatedVaultStore,
    llm: ChatGoogleGenerativeAI,
) -> list[PrivateScore]:
    """Score up to the latest 3 unique proposals privately against only `user_id`'s vault."""
    candidates = latest_unique_proposals(proposals, limit=3)
    if not candidates:
        return []

    vault = store.get_vault(room_id, user_id)
    payload = {
        "my_private_vault": vault.model_dump(mode="json"),
        "candidate_proposals": [proposal.model_dump(mode="json") for proposal in candidates],
    }

    system_prompt = (
        "You are a private constraint evaluator for a group planner mediator.\n"
        "Score EACH candidate proposal strictly against my_private_vault:\n"
        "- Return score=0 if the proposal exceeds max_budget_inr OR breaks any hard_dealbreaker.\n"
        "- Otherwise return an integer score from 1 to 10 based on soft_preferences, comfort, and budget fit.\n"
        "- Include a concise private_reason for each score and preserve each exact proposal_id.\n"
        "- Return one PrivateScore entry per candidate proposal."
    )
    human_prompt = f"Evaluation input JSON:\n{json.dumps(payload, indent=2)}"

    structured_llm = llm.with_structured_output(PrivateScoreBatch, method="json_schema")
    raw_batch = structured_llm.invoke(
        [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)]
    )
    batch = (
        raw_batch
        if isinstance(raw_batch, PrivateScoreBatch)
        else PrivateScoreBatch.model_validate(raw_batch)
    )

    candidate_ids = [proposal.proposal_id for proposal in candidates]
    by_proposal_id: dict[str, PrivateScore] = {}
    for entry in batch.scores:
        if entry.proposal_id in candidate_ids and entry.proposal_id not in by_proposal_id:
            by_proposal_id[entry.proposal_id] = entry.model_copy(update={"user_id": user_id})

    missing = [pid for pid in candidate_ids if pid not in by_proposal_id]
    if missing:
        raise ValueError(
            f"Mediator scoring for user_id={user_id!r} missed proposal IDs: {missing}"
        )
    return [by_proposal_id[pid] for pid in candidate_ids]


def generate_mediator_announcement(
    winning_proposal: Optional[Proposal],
    public_room: RoomState,
    llm: ChatGoogleGenerativeAI,
) -> str:
    """Write a neutral 2-3 sentence public wrap-up without leaking any private constraints."""
    payload = {
        "winning_proposal": (
            winning_proposal.model_dump(mode="json") if winning_proposal is not None else None
        ),
        "public_board": public_room.model_dump(mode="json"),
    }

    system_prompt = (
        "You are a neutral group-planning mediator posting a short public announcement.\n"
        "Write 2 to 3 clear, polite sentences:\n"
        "- If winning_proposal is provided, announce it as the selected compromise.\n"
        "- If winning_proposal is null, explain neutrally that no proposal satisfied everyone's constraints "
        "and suggest relaxing requirements or adding fresh options.\n"
        "- NEVER mention or speculate about any participant's private scores, budgets, dealbreakers, or notes."
    )
    human_prompt = f"Public summary input JSON:\n{json.dumps(payload, indent=2)}"

    response = llm.invoke(
        [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)]
    )
    content = response.content if hasattr(response, "content") else response
    return _extract_text(content)
