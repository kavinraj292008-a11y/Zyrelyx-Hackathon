from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from models import AgentMove, Proposal, PublicMove, RoomState, SecretVault
from vault_store import IsolatedVaultStore, build_agent_context


def _has_key_recursive(obj: Any, target_key: str) -> bool:
    if isinstance(obj, dict):
        if target_key in obj:
            return True
        return any(_has_key_recursive(value, target_key) for value in obj.values())
    if isinstance(obj, list):
        return any(_has_key_recursive(item, target_key) for item in obj)
    return False


def _create_sample_room() -> tuple[str, IsolatedVaultStore, RoomState, dict[str, SecretVault]]:
    room_id = "room-pondicherry-01"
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

    sample_proposal = Proposal(
        proposal_id="prop-1",
        title="Mahabalipuram Coastal Day Out",
        location="Mahabalipuram",
        estimated_cost_per_person=3500,
        duration_type="day_trip",
        highlights=["Shore Temple", "Beach sunset", "South Indian veg cafe"],
        proposed_by="praveen",
    )
    sample_move = PublicMove(
        round_number=1,
        user_id="praveen",
        display_name="Praveen",
        action="PROPOSE",
        public_message="How about a coastal day trip to Mahabalipuram with great photo spots?",
        proposal=sample_proposal,
    )
    public_room = RoomState(
        room_id=room_id,
        topic="Weekend group outing",
        participant_ids=list(vaults.keys()),
        participant_names={uid: vault.display_name for uid, vault in vaults.items()},
        current_proposal=sample_proposal,
        proposal_history=[sample_proposal],
        public_transcript=[sample_move],
        round_count=1,
        status="negotiating",
    )
    return room_id, store, public_room, vaults


def test_agent_context_isolation() -> None:
    room_id, store, public_room, vaults = _create_sample_room()

    assert set(store.list_room_user_ids(room_id)) == {"kavin", "rithik", "praveen"}

    for user_id, own_vault in vaults.items():
        context = build_agent_context(room_id, user_id, public_room, store)
        context_json = json.dumps(context)
        round_tripped = json.loads(context_json)

        # 1. Own max_budget_inr and secret_notes MUST be present.
        assert round_tripped["my_private_vault"]["user_id"] == user_id
        assert round_tripped["my_private_vault"]["max_budget_inr"] == own_vault.max_budget_inr
        assert round_tripped["my_private_vault"]["secret_notes"] == own_vault.secret_notes
        assert str(own_vault.max_budget_inr) in context_json
        if own_vault.secret_notes:
            assert own_vault.secret_notes in context_json

        # 2. Other users' sensitive fields MUST NOT be present anywhere in context JSON.
        for other_id, other_vault in vaults.items():
            if other_id == user_id:
                continue
            assert str(other_vault.max_budget_inr) not in context_json
            for dealbreaker in other_vault.hard_dealbreakers:
                assert dealbreaker not in context_json
            if other_vault.secret_notes:
                assert other_vault.secret_notes not in context_json

        # 3. public_board MUST contain zero private_satisfaction_score fields.
        assert not _has_key_recursive(round_tripped["public_board"], "private_satisfaction_score")
        assert "private_satisfaction_score" not in json.dumps(round_tripped["public_board"])
        assert "isolation_notice" in round_tripped and round_tripped["isolation_notice"]


def test_vault_store_isolation_and_audit() -> None:
    room_id, store, public_room, _ = _create_sample_room()

    with pytest.raises(KeyError):
        store.get_vault(room_id, "unknown_user")

    with pytest.raises(KeyError):
        store.get_vault("other-room", "kavin")

    with pytest.raises(ValueError):
        build_agent_context("other-room", "kavin", public_room, store)

    audit_vaults = store.get_all_vaults_for_audit(room_id)
    assert {v.user_id for v in audit_vaults} == {"kavin", "rithik", "praveen"}


def test_private_fields_rejected_on_public_models() -> None:
    agent_move = AgentMove(
        round_number=1,
        user_id="kavin",
        display_name="Kavin",
        action="COUNTER",
        public_message="Can we keep this lower cost and back by evening?",
        private_satisfaction_score=7,
    )
    assert agent_move.private_satisfaction_score == 7

    with pytest.raises(ValidationError):
        PublicMove(**agent_move.model_dump())

    with pytest.raises(ValidationError):
        RoomState(
            room_id="room-1",
            topic="Trip",
            public_transcript=[agent_move],  # type: ignore[list-item]
        )

    with pytest.raises(ValidationError):
        AgentMove(
            round_number=1,
            user_id="kavin",
            display_name="Kavin",
            action="ACCEPT",
            public_message="Looks good.",
            private_satisfaction_score=11,
        )


def main() -> None:
    tests = [
        test_agent_context_isolation,
        test_vault_store_isolation_and_audit,
        test_private_fields_rejected_on_public_models,
    ]
    for test_fn in tests:
        test_fn()
        print(f"PASS: {test_fn.__name__}")
    print(f"All {len(tests)} Phase 1 verification checks passed.")


if __name__ == "__main__":
    main()
