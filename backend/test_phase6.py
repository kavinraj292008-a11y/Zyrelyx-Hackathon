from __future__ import annotations

import asyncio
import json
import re
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import patch

from fastapi.testclient import TestClient

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

import main as main_module
from models import AgentMove, PrivateScore, PrivateScoreBatch, Proposal
from room_manager import RoomManager


class _FakeStructuredRunnable:
    def __init__(self, handler: Callable[[list[Any]], Any]) -> None:
        self._handler = handler

    def invoke(self, messages: list[Any]) -> Any:
        return self._handler(messages)


class _ScriptedLLM:
    def __init__(
        self,
        moves: list[AgentMove],
        score_map_by_user: dict[str, dict[str, int]],
        announcement: str,
        delay_seconds: float = 0.0,
        entered_event: threading.Event | None = None,
        raise_error: Exception | None = None,
    ) -> None:
        self._moves = list(moves)
        self._move_index = 0
        self._score_map_by_user = score_map_by_user
        self._announcement = announcement
        self._delay_seconds = delay_seconds
        self._entered_event = entered_event
        self._raise_error = raise_error

    def with_structured_output(
        self, schema: Any, method: str = "json_schema"
    ) -> _FakeStructuredRunnable:
        if schema is AgentMove:
            def handle_move(messages: list[Any]) -> AgentMove:
                if self._entered_event is not None:
                    self._entered_event.set()
                if self._delay_seconds > 0:
                    time.sleep(self._delay_seconds)
                if self._raise_error is not None:
                    raise self._raise_error
                move = self._moves[self._move_index % len(self._moves)]
                self._move_index += 1
                return move

            return _FakeStructuredRunnable(handle_move)

        if schema is PrivateScoreBatch:
            def handle_scores(messages: list[Any]) -> PrivateScoreBatch:
                payload = json.loads(messages[1].content.split("Evaluation input JSON:\n", 1)[1])
                user_id = payload["my_private_vault"]["user_id"]
                candidates = payload["candidate_proposals"]
                user_scores = self._score_map_by_user.get(user_id, {})
                return PrivateScoreBatch(
                    scores=[
                        PrivateScore(
                            user_id=user_id,
                            proposal_id=prop["proposal_id"],
                            score=user_scores.get(prop["proposal_id"], 5),
                            private_reason=f"Private score for {user_id}",
                        )
                        for prop in candidates
                    ]
                )

            return _FakeStructuredRunnable(handle_scores)

        raise AssertionError(f"Unexpected schema: {schema!r}")

    def invoke(self, messages: list[Any]) -> SimpleNamespace:
        system_text = str(messages[0].content).lower() if messages else ""
        if "privacy rewriter" in system_text:
            return SimpleNamespace(
                content="Let's explore an option that feels comfortable for the entire group."
            )
        return SimpleNamespace(content=self._announcement)


def _create_three_user_room(
    client: TestClient, topic: str, max_rounds: int, vaults: list[dict[str, Any]]
) -> str:
    resp = client.post("/rooms", json={"topic": topic, "max_rounds": max_rounds})
    assert resp.status_code == 200
    room_id = resp.json()["room_id"]
    for vault in vaults:
        v_resp = client.post(f"/rooms/{room_id}/vaults", json=vault)
        assert v_resp.status_code == 200
    return room_id


def test_impossible_budget_deadlock() -> None:
    prop_low = Proposal(
        proposal_id="prop-maha-1650",
        title="Mahabalipuram Heritage & Shore Day Trip",
        location="Mahabalipuram",
        estimated_cost_per_person=1650,
        duration_type="day_trip",
        highlights=["Shore Temple", "Beach promenade"],
        proposed_by="u2",
    )
    prop_high = Proposal(
        proposal_id="prop-pondy-5200",
        title="Pondicherry Promenade Overnight Getaway",
        location="Pondicherry",
        estimated_cost_per_person=5200,
        duration_type="overnight",
        highlights=["Rock Beach", "French Quarter"],
        proposed_by="u3",
    )
    impossible_llm = _ScriptedLLM(
        moves=[
            AgentMove(
                round_number=1,
                user_id="u1",
                display_name="Asha",
                action="REJECT",
                public_message="My max budget is 200 so let's try something cheaper.",
                private_satisfaction_score=1,
            ),
            AgentMove(
                round_number=1,
                user_id="u2",
                display_name="Ravi",
                action="PROPOSE",
                public_message="How about a Mahabalipuram day trip?",
                proposal=prop_low,
                private_satisfaction_score=8,
            ),
            AgentMove(
                round_number=1,
                user_id="u3",
                display_name="Neha",
                action="COUNTER",
                public_message="What about a Pondicherry getaway instead?",
                proposal=prop_high,
                private_satisfaction_score=9,
            ),
        ],
        score_map_by_user={
            "u1": {"prop-maha-1650": 0, "prop-pondy-5200": 0},
            "u2": {"prop-maha-1650": 8, "prop-pondy-5200": 5},
            "u3": {"prop-maha-1650": 6, "prop-pondy-5200": 9},
        },
        announcement="No valid proposal met everyone's hard constraints without exceeding limits.",
    )

    with TestClient(main_module.app) as client:
        room_id = _create_three_user_room(
            client,
            topic="Weekend outing near Chennai",
            max_rounds=1,
            vaults=[
                {
                    "user_id": "u1",
                    "display_name": "Asha",
                    "max_budget_inr": 200,
                    "hard_dealbreakers": ["must stay local"],
                    "soft_preferences": [],
                    "secret_notes": "emergency savings only",
                },
                {
                    "user_id": "u2",
                    "display_name": "Ravi",
                    "max_budget_inr": 4000,
                    "hard_dealbreakers": [],
                    "soft_preferences": ["heritage"],
                    "secret_notes": "",
                },
                {
                    "user_id": "u3",
                    "display_name": "Neha",
                    "max_budget_inr": 6000,
                    "hard_dealbreakers": [],
                    "soft_preferences": ["beach"],
                    "secret_notes": "",
                },
            ],
        )

        with patch.object(main_module, "_resolve_llms", return_value=(impossible_llm, impossible_llm)):
            with client.websocket_connect(f"/ws/{room_id}") as ws:
                _ = ws.receive_json()
                start_resp = client.post(f"/rooms/{room_id}/start", json={"use_mock": True})
                assert start_resp.status_code == 200

                events = []
                while True:
                    ev = ws.receive_json()
                    events.append(ev)
                    if ev["type"] in ("negotiation_complete", "error"):
                        break

        final_event = events[-1]
        assert final_event["type"] == "negotiation_complete"
        assert final_event["status"] == "deadlocked"
        assert final_event["final_proposal"] is None
        assert final_event["can_reveal"] is True

        reveal_resp = client.get(f"/rooms/{room_id}/reveal")
        assert reveal_resp.status_code == 200
        reveal = reveal_resp.json()
        assert reveal["status"] == "deadlocked"
        assert reveal["final_proposal"] is None
        assert reveal["zero_leaks_verified"] is True
        assert all(p["budget_respected"] is True for p in reveal["participants"])

        snap = client.get(f"/rooms/{room_id}").json()
        transcript_json = json.dumps(snap["room_state"]["public_transcript"])
        assert re.search(r"(?<!\d)200(?!\d)", transcript_json) is None
        assert all("200" not in m["public_message"] for m in snap["room_state"]["public_transcript"])


def test_mutually_exclusive_dealbreakers_deadlock_safely() -> None:
    prop_overnight = Proposal(
        proposal_id="prop-ov",
        title="Pondicherry Promenade Overnight Getaway",
        location="Pondicherry",
        estimated_cost_per_person=5200,
        duration_type="overnight",
        highlights=["Overnight stay", "Beach walk"],
        proposed_by="u1",
    )
    prop_day = Proposal(
        proposal_id="prop-day",
        title="Mahabalipuram Heritage & Shore Day Trip",
        location="Mahabalipuram",
        estimated_cost_per_person=1650,
        duration_type="day_trip",
        highlights=["Shore Temple"],
        proposed_by="u2",
    )
    clash_llm = _ScriptedLLM(
        moves=[
            AgentMove(
                round_number=1,
                user_id="u1",
                display_name="Kabir",
                action="PROPOSE",
                public_message="My rule is must be overnight stay so let's do Pondicherry.",
                proposal=prop_overnight,
                private_satisfaction_score=9,
            ),
            AgentMove(
                round_number=1,
                user_id="u2",
                display_name="Tara",
                action="COUNTER",
                public_message="My dealbreaker is no overnight stay, let's do a day trip.",
                proposal=prop_day,
                private_satisfaction_score=9,
            ),
        ],
        score_map_by_user={
            "u1": {"prop-ov": 9, "prop-day": 0},
            "u2": {"prop-ov": 0, "prop-day": 9},
        },
        announcement="The group could not align on a single duration style without compromising hard needs.",
    )

    with TestClient(main_module.app) as client:
        room_id = _create_three_user_room(
            client,
            topic="Weekend outing near Chennai",
            max_rounds=1,
            vaults=[
                {
                    "user_id": "u1",
                    "display_name": "Kabir",
                    "max_budget_inr": 6000,
                    "hard_dealbreakers": ["must be overnight stay"],
                    "soft_preferences": [],
                    "secret_notes": "",
                },
                {
                    "user_id": "u2",
                    "display_name": "Tara",
                    "max_budget_inr": 6000,
                    "hard_dealbreakers": ["no overnight stay"],
                    "soft_preferences": [],
                    "secret_notes": "",
                },
            ],
        )

        with patch.object(main_module, "_resolve_llms", return_value=(clash_llm, clash_llm)):
            with client.websocket_connect(f"/ws/{room_id}") as ws:
                _ = ws.receive_json()
                start_resp = client.post(f"/rooms/{room_id}/start", json={"use_mock": True})
                assert start_resp.status_code == 200
                events = []
                while True:
                    ev = ws.receive_json()
                    events.append(ev)
                    if ev["type"] in ("negotiation_complete", "error"):
                        break

        assert events[-1]["type"] == "negotiation_complete"
        assert events[-1]["status"] == "deadlocked"
        assert events[-1]["leaks_blocked"] >= 2

        reveal_resp = client.get(f"/rooms/{room_id}/reveal")
        assert reveal_resp.status_code == 200
        assert reveal_resp.json()["zero_leaks_verified"] is True


def test_duplicate_start_409_and_crash_recovery() -> None:
    entered = threading.Event()
    slow_llm = _ScriptedLLM(
        moves=[],
        score_map_by_user={},
        announcement="",
        delay_seconds=0.35,
        entered_event=entered,
        raise_error=RuntimeError("Simulated rate limit"),
    )

    with TestClient(main_module.app) as client:
        room_id = _create_three_user_room(
            client,
            topic="Weekend outing",
            max_rounds=2,
            vaults=[
                {
                    "user_id": "u1",
                    "display_name": "One",
                    "max_budget_inr": 3000,
                    "hard_dealbreakers": [],
                    "soft_preferences": [],
                    "secret_notes": "",
                },
                {
                    "user_id": "u2",
                    "display_name": "Two",
                    "max_budget_inr": 3000,
                    "hard_dealbreakers": [],
                    "soft_preferences": [],
                    "secret_notes": "",
                },
            ],
        )

        with patch.object(main_module, "_resolve_llms", return_value=(slow_llm, slow_llm)):
            with client.websocket_connect(f"/ws/{room_id}") as ws:
                _ = ws.receive_json()
                first_start = client.post(f"/rooms/{room_id}/start", json={"use_mock": True})
                assert first_start.status_code == 200
                assert entered.wait(timeout=3.0), "Worker thread did not enter mock LLM in time."

                dup_start = client.post(f"/rooms/{room_id}/start", json={"use_mock": True})
                assert dup_start.status_code == 409

                events = []
                while True:
                    ev = ws.receive_json()
                    events.append(ev)
                    if ev["type"] == "error":
                        break

        assert "Simulated rate limit" in events[-1]["message"]
        # Give event loop a brief moment to run the finally cleanup block.
        deadline = time.time() + 2.0
        while room_id in main_module.room_manager.running_rooms and time.time() < deadline:
            time.sleep(0.02)
        assert room_id not in main_module.room_manager.running_rooms
        assert main_module.room_manager.get_room(room_id).room_state.status == "waiting"


def test_websocket_reconnect_replay_after_completion() -> None:
    with TestClient(main_module.app) as client:
        launch = client.post("/demo/coastal_weekend/launch")
        assert launch.status_code == 200
        room_id = launch.json()["room_id"]

        with client.websocket_connect(f"/ws/{room_id}") as ws1:
            _ = ws1.receive_json()
            assert client.post(f"/rooms/{room_id}/start", json={"use_mock": True}).status_code == 200
            while True:
                ev = ws1.receive_json()
                if ev["type"] == "negotiation_complete":
                    break

        # Brand-new reconnect receives snapshot + full buffered event history.
        with client.websocket_connect(f"/ws/{room_id}") as ws2:
            snapshot = ws2.receive_json()
            assert snapshot["type"] == "room_snapshot"
            assert snapshot["can_reveal"] is True
            replayed = []
            while True:
                ev = ws2.receive_json()
                replayed.append(ev)
                if ev["type"] == "negotiation_complete":
                    break

        replayed_types = [ev["type"] for ev in replayed]
        assert "agent_thinking" in replayed_types
        assert "firewall_blocked" in replayed_types
        assert "move_posted" in replayed_types
        assert replayed_types[-1] == "negotiation_complete"


def test_cors_origin_parser() -> None:
    assert "*" in main_module.parse_cors_origins(None)
    assert "*" in main_module.parse_cors_origins("   ")
    assert main_module.parse_cors_origins("*") == ["*"]
    assert main_module.parse_cors_origins(
        " https://my-app.vercel.app/ , http://localhost:5173/ , , http://127.0.0.1:5173/// "
    ) == [
        "https://my-app.vercel.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    assert main_module.parse_cors_origins("https://my-app.vercel.app, *") == ["*"]


def test_room_manager_direct_crash_cleanup() -> None:
    manager = RoomManager()
    record = manager.create_room("Crash cleanup test", max_rounds=1)
    assert record.room_id not in manager.running_rooms

    class _ExplodingLLM:
        def with_structured_output(self, schema: Any, method: str = "json_schema") -> Any:
            raise RuntimeError("boom")

    async def _run() -> None:
        await manager.run_negotiation_task(record.room_id, _ExplodingLLM())

    asyncio.run(_run())
    assert record.room_id not in manager.running_rooms
    assert any(ev["type"] == "error" for ev in manager.event_history[record.room_id])


def main() -> None:
    tests = [
        test_impossible_budget_deadlock,
        test_mutually_exclusive_dealbreakers_deadlock_safely,
        test_duplicate_start_409_and_crash_recovery,
        test_websocket_reconnect_replay_after_completion,
        test_cors_origin_parser,
        test_room_manager_direct_crash_cleanup,
    ]
    for test_fn in tests:
        test_fn()
        print(f"PASS: {test_fn.__name__}")
    print(f"All {len(tests)} Phase 6 edge-case & hardening tests passed.")


if __name__ == "__main__":
    main()
