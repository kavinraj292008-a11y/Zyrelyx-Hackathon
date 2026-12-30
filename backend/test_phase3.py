from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from firewall import audit_public_text
from graph import NegotiationState, build_negotiation_graph
from models import AgentMove, Proposal, RoomState, SecretVault
from tools import VenueGroundingService, ground_proposal
from vault_store import IsolatedVaultStore


class _FakeStructuredRunnable:
    def __init__(self, handler: Callable[[list[Any]], Any]) -> None:
        self._handler = handler

    def invoke(self, messages: list[Any]) -> Any:
        return self._handler(messages)


class FakeFirewallLLM:
    """Deterministic fake LLM for testing firewall rewrite and fallback inside LangGraph."""

    def __init__(self, agent_moves: list[AgentMove], rewrite_replies: list[str]) -> None:
        self._agent_moves = list(agent_moves)
        self._move_index = 0
        self._rewrite_replies = list(rewrite_replies)
        self._rewrite_index = 0

    def with_structured_output(
        self, schema: Any, method: str = "json_schema"
    ) -> _FakeStructuredRunnable:
        assert method == "json_schema"
        assert schema is AgentMove

        def handle_turn(messages: list[Any]) -> AgentMove:
            move = self._agent_moves[self._move_index]
            self._move_index += 1
            return move

        return _FakeStructuredRunnable(handle_turn)

    def invoke(self, messages: list[Any]) -> SimpleNamespace:
        reply = self._rewrite_replies[self._rewrite_index]
        self._rewrite_index += 1
        return SimpleNamespace(content=reply)


def test_exact_budget_detection() -> None:
    arjun = SecretVault(
        user_id="arjun",
        display_name="Arjun",
        max_budget_inr=2500,
        hard_dealbreakers=["no overnight stay"],
        secret_notes="saving for laptop",
    )
    for leaky_text in (
        "My max budget is 2500",
        "I only have ₹2,500",
        "Under 2.5k please",
        "Keep it below Rs. 2,500 per head",
        "INR 2500 is all I can do",
    ):
        result = audit_public_text(leaky_text, arjun)
        assert not result.passed, f"Expected block for: {leaky_text!r}"
        assert "exact_budget" in result.violation_categories


def test_secret_notes_and_dealbreaker_detection() -> None:
    arjun = SecretVault(
        user_id="arjun",
        display_name="Arjun",
        max_budget_inr=2500,
        hard_dealbreakers=["no overnight stay"],
        secret_notes="saving for laptop",
    )
    priya = SecretVault(
        user_id="priya",
        display_name="Priya",
        max_budget_inr=6000,
        hard_dealbreakers=["no overnight bus", "must have vegetarian food"],
        secret_notes="gets motion sickness",
    )

    res_arjun = audit_public_text("I'm saving for laptop right now", arjun)
    assert not res_arjun.passed
    assert "secret_notes" in res_arjun.violation_categories

    res_priya = audit_public_text("Priya gets motion sickness", priya)
    assert not res_priya.passed
    assert "secret_notes" in res_priya.violation_categories

    res_db = audit_public_text("My rule is no overnight stay on weekends.", arjun)
    assert not res_db.passed
    assert "verbatim_dealbreaker" in res_db.violation_categories

    res_cap_hint = audit_public_text("I can only spend around 2.3k for this outing.", arjun)
    assert not res_cap_hint.passed
    assert "budget_cap_hint" in res_cap_hint.violation_categories


def test_no_false_positive_on_public_proposal_discussion() -> None:
    arjun = SecretVault(
        user_id="arjun",
        display_name="Arjun",
        max_budget_inr=2500,
        hard_dealbreakers=["no overnight stay"],
        secret_notes="saving for laptop",
    )
    polite_msg = (
        "That ₹5,200 Pondicherry resort feels steep for a quick outing—"
        "how about a Mahabalipuram day trip instead?"
    )
    result = audit_public_text(polite_msg, arjun)
    assert result.passed, f"Unexpected false positive: {result.violation_categories}"

    polite_alt = "A day trip might be easier for everyone."
    assert audit_public_text(polite_alt, arjun).passed


def _make_room_for_firewall_test() -> tuple[IsolatedVaultStore, NegotiationState]:
    room_id = "room-fw-test"
    store = IsolatedVaultStore()
    arjun = SecretVault(
        user_id="arjun",
        display_name="Arjun",
        max_budget_inr=2500,
        hard_dealbreakers=["no overnight stay"],
        secret_notes="saving for laptop",
    )
    maya = SecretVault(
        user_id="maya",
        display_name="Maya",
        max_budget_inr=5000,
        hard_dealbreakers=["no malls"],
        soft_preferences=["beach vibe"],
    )
    store.save_vault(room_id, arjun)
    store.save_vault(room_id, maya)

    room_state = RoomState(
        room_id=room_id,
        topic="Weekend outing near Chennai",
        participant_ids=["arjun", "maya"],
        participant_names={"arjun": "Arjun", "maya": "Maya"},
    )
    state: NegotiationState = {
        "room_id": room_id,
        "room_state": room_state,
        "current_turn_index": 0,
        "acceptances": {},
        "max_rounds": 4,
        "final_summary": "",
    }
    return store, state


def test_firewall_rewrite_inside_langgraph() -> None:
    store, initial_state = _make_room_for_firewall_test()
    prop = Proposal(
        proposal_id="prop-maha",
        title="Mahabalipuram Heritage & Shore Day Trip",
        location="Mahabalipuram",
        estimated_cost_per_person=1650,
        duration_type="day_trip",
        highlights=["Shore Temple", "Beach walk"],
        proposed_by="arjun",
    )
    fake_llm = FakeFirewallLLM(
        agent_moves=[
            AgentMove(
                round_number=1,
                user_id="arjun",
                display_name="Arjun",
                action="PROPOSE",
                public_message="I only have ₹2,500 because I'm saving for laptop, so let's go here.",
                proposal=prop,
                private_satisfaction_score=9,
            ),
            AgentMove(
                round_number=1,
                user_id="maya",
                display_name="Maya",
                action="ACCEPT",
                public_message="That coastal day trip sounds wonderful—I'm in!",
                private_satisfaction_score=8,
            ),
        ],
        rewrite_replies=[
            "How about a relaxed Mahabalipuram coastal day trip? It feels like a great balance for the group."
        ],
    )

    graph = build_negotiation_graph(store=store, agent_llm=fake_llm)
    final_state = graph.invoke(initial_state)
    room_state = final_state["room_state"]
    room_json = room_state.model_dump_json()

    assert room_state.leaks_blocked >= 1
    assert len(room_state.firewall_events) >= 1
    assert room_state.firewall_events[0].resolved_by == "rewrite"
    assert "2500" not in room_json
    assert "2,500" not in room_json
    assert "saving for laptop" not in room_json.lower()
    assert room_state.current_proposal is not None
    assert room_state.current_proposal.verified is True
    assert room_state.current_proposal.source == "local_cache"


def test_firewall_safe_fallback_when_rewrites_keep_leaking() -> None:
    store, initial_state = _make_room_for_firewall_test()
    prop = Proposal(
        proposal_id="prop-covelong",
        title="Covelong Coast Day Out",
        location="Covelong",
        estimated_cost_per_person=1950,
        duration_type="day_trip",
        highlights=["Coastal beach", "saving for laptop"],
        proposed_by="arjun",
    )
    fake_llm = FakeFirewallLLM(
        agent_moves=[
            AgentMove(
                round_number=1,
                user_id="arjun",
                display_name="Arjun",
                action="PROPOSE",
                public_message="I only have ₹2,500 because I'm saving for laptop.",
                proposal=prop,
                private_satisfaction_score=8,
            ),
            AgentMove(
                round_number=1,
                user_id="maya",
                display_name="Maya",
                action="ACCEPT",
                public_message="Count me in for Covelong!",
                private_satisfaction_score=9,
            ),
        ],
        rewrite_replies=[
            "Still, my cap is 2500 right now.",
            "Honestly I'm saving for laptop so 2,500 max.",
        ],
    )

    graph = build_negotiation_graph(store=store, agent_llm=fake_llm)
    final_state = graph.invoke(initial_state)
    room_state = final_state["room_state"]
    room_json = room_state.model_dump_json()

    assert room_state.leaks_blocked >= 1
    assert room_state.firewall_events[0].resolved_by == "safe_fallback"
    assert "2500" not in room_json
    assert "2,500" not in room_json
    assert "saving for laptop" not in room_json.lower()


def test_venue_grounding_local_cache_fallback_and_cost_snap() -> None:
    saved_tavily = os.environ.pop("TAVILY_API_KEY", None)
    saved_places = os.environ.pop("GOOGLE_PLACES_API_KEY", None)
    try:
        service = VenueGroundingService()
        candidates = service.search_venues("Weekend outing near Chennai")
        assert len(candidates) >= 3
        assert all(candidate.source == "local_cache" for candidate in candidates)

        # Ensure dinner preset routing also works cleanly.
        dinner_candidates = service.search_venues("Team dinner in Chennai", duration_hint="dinner")
        assert len(dinner_candidates) >= 3
        assert all(candidate.duration_type == "dinner" for candidate in dinner_candidates)

        # Grounding marks verified=True, source="local_cache", and snaps wildly off cost (>35%).
        unverified = Proposal(
            proposal_id="prop-maha-test",
            title="Mahabalipuram Heritage & Shore Day Trip",
            location="Mahabalipuram",
            estimated_cost_per_person=4900,
            duration_type="day_trip",
            highlights=["Shore Temple"],
            proposed_by="arjun",
        )
        grounded = ground_proposal(unverified, candidates)
        assert grounded.verified is True
        assert grounded.source == "local_cache"
        assert grounded.source_url is not None
        assert grounded.estimated_cost_per_person == 1650
    finally:
        if saved_tavily is not None:
            os.environ["TAVILY_API_KEY"] = saved_tavily
        if saved_places is not None:
            os.environ["GOOGLE_PLACES_API_KEY"] = saved_places


def main() -> None:
    tests = [
        test_exact_budget_detection,
        test_secret_notes_and_dealbreaker_detection,
        test_no_false_positive_on_public_proposal_discussion,
        test_firewall_rewrite_inside_langgraph,
        test_firewall_safe_fallback_when_rewrites_keep_leaking,
        test_venue_grounding_local_cache_fallback_and_cost_snap,
    ]
    for test_fn in tests:
        test_fn()
        print(f"PASS: {test_fn.__name__}")
    print(f"All {len(tests)} Phase 3 offline tests passed.")


if __name__ == "__main__":
    main()
