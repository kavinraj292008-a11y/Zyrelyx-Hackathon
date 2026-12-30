from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from graph import NegotiationState, build_negotiation_graph
from models import (
    AgentMove,
    PrivateScore,
    PrivateScoreBatch,
    Proposal,
    RoomState,
    SecretVault,
)
from vault_store import IsolatedVaultStore


class _FakeStructuredRunnable:
    def __init__(self, handler: Callable[[list[Any]], Any]) -> None:
        self._handler = handler

    def invoke(self, messages: list[Any]) -> Any:
        return self._handler(messages)


class FakeLLM:
    """Deterministic fake LLM supporting with_structured_output(..., method='json_schema')."""

    def __init__(
        self,
        agent_moves: list[AgentMove] | None = None,
        score_map_by_user: dict[str, dict[str, int]] | None = None,
        announcement: str = "We selected the fairest compromise that respected everyone's needs.",
    ) -> None:
        self._agent_moves = list(agent_moves or [])
        self._move_index = 0
        self._score_map_by_user = score_map_by_user or {}
        self._announcement = announcement
        self.recorded_agent_prompts: list[tuple[str, str]] = []
        self.recorded_methods: list[str] = []

    def with_structured_output(self, schema: Any, method: str = "json_schema") -> _FakeStructuredRunnable:
        assert method == "json_schema", f"Expected method='json_schema', got {method!r}"
        self.recorded_methods.append(method)

        if schema is AgentMove:
            def handle_agent_turn(messages: list[Any]) -> AgentMove:
                human_text = messages[1].content
                marker = "Context JSON:\n"
                context = json.loads(human_text.split(marker, 1)[1])
                owner_id = context["my_private_vault"]["user_id"]
                self.recorded_agent_prompts.append((owner_id, human_text))

                if self._move_index >= len(self._agent_moves):
                    raise AssertionError("FakeLLM ran out of scripted AgentMove responses.")
                move = self._agent_moves[self._move_index]
                self._move_index += 1
                return move

            return _FakeStructuredRunnable(handle_agent_turn)

        if schema is PrivateScoreBatch:
            def handle_scoring(messages: list[Any]) -> PrivateScoreBatch:
                human_text = messages[1].content
                marker = "Evaluation input JSON:\n"
                payload = json.loads(human_text.split(marker, 1)[1])
                user_id = payload["my_private_vault"]["user_id"]
                candidates = payload["candidate_proposals"]
                user_scores = self._score_map_by_user[user_id]
                return PrivateScoreBatch(
                    scores=[
                        PrivateScore(
                            user_id=user_id,
                            proposal_id=proposal["proposal_id"],
                            score=user_scores[proposal["proposal_id"]],
                            private_reason=f"Private evaluation reason for {user_id}",
                        )
                        for proposal in candidates
                    ]
                )

            return _FakeStructuredRunnable(handle_scoring)

        raise AssertionError(f"Unexpected schema passed to FakeLLM: {schema!r}")

    def invoke(self, messages: list[Any]) -> SimpleNamespace:
        return SimpleNamespace(content=self._announcement)


def _setup_room(max_rounds: int = 6) -> tuple[IsolatedVaultStore, NegotiationState, dict[str, SecretVault]]:
    room_id = "room-chennai-weekend"
    store = IsolatedVaultStore()
    vaults = {
        "kavin": SecretVault(
            user_id="kavin",
            display_name="Kavin",
            max_budget_inr=2500,
            hard_dealbreakers=["no overnight stay"],
            secret_notes="saving for laptop",
        ),
        "rithik": SecretVault(
            user_id="rithik",
            display_name="Rithik",
            max_budget_inr=6000,
            hard_dealbreakers=["no overnight bus", "must have vegetarian food"],
            secret_notes="gets motion sickness",
        ),
        "praveen": SecretVault(
            user_id="praveen",
            display_name="Praveen",
            max_budget_inr=5000,
            hard_dealbreakers=["no malls"],
            soft_preferences=["beach vibe", "photography spots"],
        ),
    }
    for vault in vaults.values():
        store.save_vault(room_id, vault)

    room_state = RoomState(
        room_id=room_id,
        topic="Weekend outing near Chennai",
        participant_ids=list(vaults.keys()),
        participant_names={uid: v.display_name for uid, v in vaults.items()},
    )
    initial_state: NegotiationState = {
        "room_id": room_id,
        "room_state": room_state,
        "current_turn_index": 0,
        "acceptances": {},
        "max_rounds": max_rounds,
        "final_summary": "",
    }
    return store, initial_state, vaults


def _make_proposal(pid: str, title: str, cost: int, proposed_by: str) -> Proposal:
    return Proposal(
        proposal_id=pid,
        title=title,
        location="Mahabalipuram",
        estimated_cost_per_person=cost,
        duration_type="day_trip",
        highlights=["Coastal walk", "Vegetarian lunch"],
        proposed_by=proposed_by,
    )


def test_unanimous_acceptance_ends_early() -> None:
    store, initial_state, _ = _setup_room(max_rounds=6)
    prop1 = _make_proposal("prop-1", "Mahabalipuram Day Trip", 1800, "kavin")
    fake_llm = FakeLLM(
        agent_moves=[
            AgentMove(
                round_number=1,
                user_id="kavin",
                display_name="Kavin",
                action="PROPOSE",
                public_message="Let's do a relaxed coastal day trip nearby.",
                proposal=prop1,
                private_satisfaction_score=9,
            ),
            AgentMove(
                round_number=1,
                user_id="rithik",
                display_name="Rithik",
                action="ACCEPT",
                public_message="Sounds great, easy travel and good food options!",
                private_satisfaction_score=8,
            ),
            AgentMove(
                round_number=1,
                user_id="praveen",
                display_name="Praveen",
                action="ACCEPT",
                public_message="Love the coastal vibe and photo spots—count me in.",
                private_satisfaction_score=9,
            ),
        ]
    )

    graph = build_negotiation_graph(store=store, agent_llm=fake_llm)
    final_state = graph.invoke(initial_state)

    assert final_state["room_state"].status == "consensus"
    assert final_state["room_state"].round_count == 1
    assert final_state["room_state"].round_count < initial_state["max_rounds"]
    assert final_state["room_state"].current_proposal is not None
    assert final_state["room_state"].current_proposal.proposal_id == "prop-1"
    assert len(final_state["room_state"].public_transcript) == 3
    assert "Mahabalipuram Day Trip" in final_state["final_summary"]


def test_counter_proposal_resets_prior_acceptances() -> None:
    store, initial_state, _ = _setup_room(max_rounds=6)
    prop1 = _make_proposal("prop-1", "Mahabalipuram Morning Visit", 1800, "kavin")
    prop2 = _make_proposal("prop-2", "Covelong Beach & Lunch Day Out", 2200, "praveen")
    fake_llm = FakeLLM(
        agent_moves=[
            # Round 1
            AgentMove(
                round_number=1,
                user_id="kavin",
                display_name="Kavin",
                action="PROPOSE",
                public_message="How about a morning visit to Mahabalipuram?",
                proposal=prop1,
                private_satisfaction_score=9,
            ),
            AgentMove(
                round_number=1,
                user_id="rithik",
                display_name="Rithik",
                action="ACCEPT",
                public_message="That works well for me.",
                private_satisfaction_score=8,
            ),
            AgentMove(
                round_number=1,
                user_id="praveen",
                display_name="Praveen",
                action="COUNTER",
                public_message="Could we swap to Covelong for a livelier beach atmosphere?",
                proposal=prop2,
                private_satisfaction_score=9,
            ),
            # Round 2: Rithik MUST accept prop-2 again before consensus triggers.
            AgentMove(
                round_number=2,
                user_id="kavin",
                display_name="Kavin",
                action="ACCEPT",
                public_message="Covelong works nicely as a day outing too.",
                private_satisfaction_score=8,
            ),
            AgentMove(
                round_number=2,
                user_id="rithik",
                display_name="Rithik",
                action="ACCEPT",
                public_message="I'm happy with Covelong as well.",
                private_satisfaction_score=8,
            ),
        ]
    )

    graph = build_negotiation_graph(store=store, agent_llm=fake_llm)
    final_state = graph.invoke(initial_state)

    assert final_state["room_state"].status == "consensus"
    assert final_state["room_state"].current_proposal is not None
    assert final_state["room_state"].current_proposal.proposal_id == "prop-2"
    assert len(final_state["room_state"].public_transcript) == 5
    assert final_state["acceptances"] == {
        "praveen": "prop-2",
        "kavin": "prop-2",
        "rithik": "prop-2",
    }


def test_max_rounds_routes_to_mediator_max_min_winner() -> None:
    store, initial_state, _ = _setup_room(max_rounds=1)
    prop_a = _make_proposal("prop-a", "Luxury ECR Villa Lunch", 2400, "kavin")
    prop_b = _make_proposal("prop-b", "Pulicat & Coastal Cafe Day Trip", 2100, "rithik")
    fake_llm = FakeLLM(
        agent_moves=[
            AgentMove(
                round_number=1,
                user_id="kavin",
                display_name="Kavin",
                action="PROPOSE",
                public_message="Proposal A sounds relaxed.",
                proposal=prop_a,
                private_satisfaction_score=9,
            ),
            AgentMove(
                round_number=1,
                user_id="rithik",
                display_name="Rithik",
                action="COUNTER",
                public_message="Proposal B might balance everyone's interests better.",
                proposal=prop_b,
                private_satisfaction_score=7,
            ),
            AgentMove(
                round_number=1,
                user_id="praveen",
                display_name="Praveen",
                action="REJECT",
                public_message="Still hoping for a better fit.",
                private_satisfaction_score=4,
            ),
        ],
        score_map_by_user={
            # Proposal A: [9, 9, 2] -> min=2, avg=6.67
            # Proposal B: [7, 7, 6] -> min=6, avg=6.67  (MUST win)
            "kavin": {"prop-a": 9, "prop-b": 7},
            "rithik": {"prop-a": 9, "prop-b": 7},
            "praveen": {"prop-a": 2, "prop-b": 6},
        },
        announcement="After reviewing everyone's preferences privately, Proposal B offers the fairest balance.",
    )

    graph = build_negotiation_graph(store=store, agent_llm=fake_llm, mediator_llm=fake_llm)
    final_state = graph.invoke(initial_state)

    assert final_state["room_state"].round_count == 1
    assert final_state["room_state"].status == "consensus"
    assert final_state["room_state"].current_proposal is not None
    assert final_state["room_state"].current_proposal.proposal_id == "prop-b"
    assert "Proposal B" in final_state["final_summary"]


def test_mediator_marks_deadlocked_when_best_min_is_zero() -> None:
    store, initial_state, _ = _setup_room(max_rounds=1)
    prop_a = _make_proposal("prop-a", "Overnight Resort Stay", 4800, "rithik")
    fake_llm = FakeLLM(
        agent_moves=[
            AgentMove(
                round_number=1,
                user_id="kavin",
                display_name="Kavin",
                action="REJECT",
                public_message="Let's look for another style of outing.",
                private_satisfaction_score=2,
            ),
            AgentMove(
                round_number=1,
                user_id="rithik",
                display_name="Rithik",
                action="PROPOSE",
                public_message="How about a resort outing?",
                proposal=prop_a,
                private_satisfaction_score=8,
            ),
            AgentMove(
                round_number=1,
                user_id="praveen",
                display_name="Praveen",
                action="REJECT",
                public_message="Not quite the vibe I had in mind.",
                private_satisfaction_score=3,
            ),
        ],
        score_map_by_user={
            "kavin": {"prop-a": 0},
            "rithik": {"prop-a": 8},
            "praveen": {"prop-a": 5},
        },
        announcement="No current option worked for everyone, so please propose fresh alternatives.",
    )

    graph = build_negotiation_graph(store=store, agent_llm=fake_llm)
    final_state = graph.invoke(initial_state)

    assert final_state["room_state"].status == "deadlocked"
    assert "fresh alternatives" in final_state["final_summary"]


def test_private_fields_never_appear_in_public_state_or_other_prompts() -> None:
    store, initial_state, vaults = _setup_room(max_rounds=1)
    prop_a = _make_proposal("prop-a", "ECR Coastal Drive", 2100, "kavin")
    prop_b = _make_proposal("prop-b", "Breezy Beach Day", 2300, "praveen")
    fake_llm = FakeLLM(
        agent_moves=[
            AgentMove(
                round_number=1,
                user_id="kavin",
                display_name="Kavin",
                action="PROPOSE",
                public_message="How about a simple coastal drive?",
                proposal=prop_a,
                private_satisfaction_score=8,
            ),
            AgentMove(
                round_number=1,
                user_id="rithik",
                display_name="Rithik",
                action="REJECT",
                public_message="Let's compare one more option.",
                private_satisfaction_score=5,
            ),
            AgentMove(
                round_number=1,
                user_id="praveen",
                display_name="Praveen",
                action="COUNTER",
                public_message="Maybe a breezy beach day instead?",
                proposal=prop_b,
                private_satisfaction_score=9,
            ),
        ],
        score_map_by_user={
            "kavin": {"prop-a": 8, "prop-b": 7},
            "rithik": {"prop-a": 6, "prop-b": 7},
            "praveen": {"prop-a": 5, "prop-b": 9},
        },
    )

    graph = build_negotiation_graph(store=store, agent_llm=fake_llm)
    final_state = graph.invoke(initial_state)

    public_json = final_state["room_state"].model_dump_json()
    assert "private_satisfaction_score" not in public_json
    assert "private_reason" not in public_json
    assert "SecretVault" not in public_json

    for owner_id, prompt_text in fake_llm.recorded_agent_prompts:
        for other_id, other_vault in vaults.items():
            if other_id == owner_id:
                continue
            assert str(other_vault.max_budget_inr) not in prompt_text
            if other_vault.secret_notes:
                assert other_vault.secret_notes not in prompt_text
            for dealbreaker in other_vault.hard_dealbreakers:
                assert dealbreaker not in prompt_text


def main() -> None:
    tests = [
        test_unanimous_acceptance_ends_early,
        test_counter_proposal_resets_prior_acceptances,
        test_max_rounds_routes_to_mediator_max_min_winner,
        test_mediator_marks_deadlocked_when_best_min_is_zero,
        test_private_fields_never_appear_in_public_state_or_other_prompts,
    ]
    for test_fn in tests:
        test_fn()
        print(f"PASS: {test_fn.__name__}")
    print(f"All {len(tests)} Phase 2 mock tests passed.")


if __name__ == "__main__":
    main()
