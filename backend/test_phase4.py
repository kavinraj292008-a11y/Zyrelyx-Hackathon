from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from main import app


def test_health_and_demo_presets_public_only() -> None:
    with TestClient(app) as client:
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        health_data = health_resp.json()
        assert health_data["status"] == "ok"
        assert isinstance(health_data["llm_configured"], bool)
        assert health_data["venue_provider"] in ("tavily", "google_places", "local_cache")

        presets_resp = client.get("/demo/presets")
        assert presets_resp.status_code == 200
        presets = presets_resp.json()
        assert len(presets) == 3
        assert {item["preset_id"] for item in presets} == {
            "coastal_weekend",
            "team_dinner",
            "deadlock_mediator",
        }

        raw_presets = json.dumps(presets).lower()
        assert "2500" not in raw_presets
        assert "saving for laptop" not in raw_presets
        assert "motion sickness" not in raw_presets


def test_custom_room_seals_vaults_privately() -> None:
    with TestClient(app) as client:
        create_resp = client.post("/rooms", json={"topic": "Team outing in Chennai", "max_rounds": 4})
        assert create_resp.status_code == 200
        room_id = create_resp.json()["room_id"]
        assert len(room_id) == 6

        vaults = [
            {
                "user_id": "arjun",
                "display_name": "Arjun",
                "max_budget_inr": 2500,
                "hard_dealbreakers": ["no overnight stay"],
                "soft_preferences": [],
                "secret_notes": "saving for laptop",
            },
            {
                "user_id": "priya",
                "display_name": "Priya",
                "max_budget_inr": 6000,
                "hard_dealbreakers": ["must have vegetarian food"],
                "soft_preferences": [],
                "secret_notes": "gets motion sickness",
            },
            {
                "user_id": "karthik",
                "display_name": "Karthik",
                "max_budget_inr": 5000,
                "hard_dealbreakers": ["no malls"],
                "soft_preferences": ["beach vibe"],
                "secret_notes": "",
            },
        ]
        for vault in vaults:
            resp = client.post(f"/rooms/{room_id}/vaults", json=vault)
            assert resp.status_code == 200
            assert resp.json()["status"] == "sealed"

        snap_resp = client.get(f"/rooms/{room_id}")
        assert snap_resp.status_code == 200
        snap = snap_resp.json()
        assert len(snap["sealed_vaults"]) == 3
        assert all(item["vault_locked"] is True for item in snap["sealed_vaults"])

        snap_json = json.dumps(snap).lower()
        assert "max_budget_inr" not in snap_json
        assert "hard_dealbreakers" not in snap_json
        assert "secret_notes" not in snap_json
        assert "2500" not in snap_json
        assert "saving for laptop" not in snap_json
        assert "motion sickness" not in snap_json


def test_reveal_forbidden_while_waiting() -> None:
    with TestClient(app) as client:
        create_resp = client.post("/rooms", json={"topic": "Weekend trip"})
        room_id = create_resp.json()["room_id"]
        reveal_resp = client.get(f"/rooms/{room_id}/reveal")
        assert reveal_resp.status_code == 403


def test_demo_websocket_stream_and_reveal_audit() -> None:
    with TestClient(app) as client:
        launch_resp = client.post("/demo/coastal_weekend/launch")
        assert launch_resp.status_code == 200
        room_id = launch_resp.json()["room_id"]

        with client.websocket_connect(f"/ws/{room_id}") as ws:
            initial = ws.receive_json()
            assert initial["type"] == "room_snapshot"
            assert initial["can_reveal"] is False

            start_resp = client.post(f"/rooms/{room_id}/start", json={"use_mock": True})
            assert start_resp.status_code == 200
            assert start_resp.json()["status"] == "started"

            events = []
            while True:
                event = ws.receive_json()
                events.append(event)
                if event["type"] in ("negotiation_complete", "error"):
                    break

        event_types = [event["type"] for event in events]
        assert "error" not in event_types, f"Unexpected WS error event: {events}"

        first_thinking = event_types.index("agent_thinking")
        first_fw_blocked = event_types.index("firewall_blocked")
        first_move = event_types.index("move_posted")
        complete_idx = event_types.index("negotiation_complete")
        assert first_thinking < first_fw_blocked < first_move < complete_idx

        final_event = events[complete_idx]
        assert final_event["status"] == "consensus"
        assert final_event["leaks_blocked"] >= 1
        assert final_event["can_reveal"] is True

        # Ensure streamed WS events never leaked Arjun's private secrets.
        ws_blob = json.dumps(events).lower()
        assert "2500" not in ws_blob
        assert "2,500" not in ws_blob
        assert "saving for laptop" not in ws_blob

        # Post-consensus Reveal Audit succeeds and passes privacy & budget checks.
        reveal_resp = client.get(f"/rooms/{room_id}/reveal")
        assert reveal_resp.status_code == 200
        reveal = reveal_resp.json()
        assert reveal["status"] == "consensus"
        assert reveal["zero_leaks_verified"] is True
        assert reveal["leaks_blocked"] >= 1
        assert len(reveal["participants"]) == 3
        assert all(item["budget_respected"] is True for item in reveal["participants"])
        assert all(item["public_leaks_found"] == 0 for item in reveal["participants"])


def test_deadlock_mediator_preset_streams_mediating_event() -> None:
    with TestClient(app) as client:
        launch_resp = client.post("/demo/deadlock_mediator/launch")
        assert launch_resp.status_code == 200
        room_id = launch_resp.json()["room_id"]

        with client.websocket_connect(f"/ws/{room_id}") as ws:
            _ = ws.receive_json()  # room_snapshot
            start_resp = client.post(f"/rooms/{room_id}/start", json={"use_mock": True})
            assert start_resp.status_code == 200

            events = []
            while True:
                event = ws.receive_json()
                events.append(event)
                if event["type"] in ("negotiation_complete", "error"):
                    break

        event_types = [event["type"] for event in events]
        assert "error" not in event_types
        assert "firewall_blocked" in event_types
        assert "mediating_started" in event_types
        final_event = events[-1]
        assert final_event["type"] == "negotiation_complete"
        assert final_event["status"] == "consensus"
        assert final_event["final_proposal"]["estimated_cost_per_person"] == 1650


def main() -> None:
    tests = [
        test_health_and_demo_presets_public_only,
        test_custom_room_seals_vaults_privately,
        test_reveal_forbidden_while_waiting,
        test_demo_websocket_stream_and_reveal_audit,
        test_deadlock_mediator_preset_streams_mediating_event,
    ]
    for test_fn in tests:
        test_fn()
        print(f"PASS: {test_fn.__name__}")
    print(f"All {len(tests)} Phase 4 API & WebSocket tests passed.")


if __name__ == "__main__":
    main()
