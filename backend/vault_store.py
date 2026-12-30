from __future__ import annotations

from typing import Any

try:
    from .models import RoomState, SecretVault
except ImportError:
    from models import RoomState, SecretVault

ISOLATION_NOTICE = (
    "PRIVACY RULE: Never disclose, quote, hint at, or paraphrase exact numbers "
    "(such as max_budget_inr), hard_dealbreakers text, or secret_notes from "
    "my_private_vault in any public message or proposal. Express constraints only "
    "through acceptable preferences, counters, or accept/reject decisions."
)


class IsolatedVaultStore:
    """In-memory vault store enforcing hard (room_id, user_id) isolation."""

    def __init__(self) -> None:
        self._vaults: dict[tuple[str, str], SecretVault] = {}

    def save_vault(self, room_id: str, vault: SecretVault) -> None:
        self._vaults[(room_id, vault.user_id)] = vault.model_copy(deep=True)

    def get_vault(self, room_id: str, user_id: str) -> SecretVault:
        key = (room_id, user_id)
        if key not in self._vaults:
            raise KeyError(f"No vault found for room_id={room_id!r}, user_id={user_id!r}")
        return self._vaults[key].model_copy(deep=True)

    def list_room_user_ids(self, room_id: str) -> list[str]:
        return [user_id for (stored_room_id, user_id) in self._vaults if stored_room_id == room_id]

    def get_all_vaults_for_audit(self, room_id: str) -> list[SecretVault]:
        """Post-consensus Reveal Toggle / Firewall use ONLY. Never pass to agent context."""
        return [
            vault.model_copy(deep=True)
            for (stored_room_id, _), vault in self._vaults.items()
            if stored_room_id == room_id
        ]


def build_agent_context(
    room_id: str,
    user_id: str,
    public_room: RoomState,
    store: IsolatedVaultStore,
) -> dict[str, Any]:
    """Build a JSON-serializable context containing only this user's vault and public board."""
    if public_room.room_id != room_id:
        raise ValueError(
            f"Room mismatch: context requested for room_id={room_id!r}, "
            f"got public_room.room_id={public_room.room_id!r}"
        )

    my_vault = store.get_vault(room_id, user_id)
    return {
        "my_private_vault": my_vault.model_dump(mode="json"),
        "public_board": public_room.model_dump(mode="json"),
        "isolation_notice": ISOLATION_NOTICE,
    }
