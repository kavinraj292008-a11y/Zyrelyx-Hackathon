from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from agents import get_llm
from firewall import audit_public_text
from graph import NegotiationState, build_negotiation_graph
from models import RoomState, SecretVault
from vault_store import IsolatedVaultStore


def _configure_utf8_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _create_demo_room() -> tuple[IsolatedVaultStore, NegotiationState]:
    room_id = "demo-chennai-phase3"
    store = IsolatedVaultStore()
    vaults = [
        SecretVault(
            user_id="kavin",
            display_name="Kavin",
            max_budget_inr=2500,
            hard_dealbreakers=["no overnight stay"],
            secret_notes="saving for laptop",
        ),
        SecretVault(
            user_id="rithik",
            display_name="Rithik",
            max_budget_inr=6000,
            hard_dealbreakers=["no overnight bus", "must have vegetarian food"],
            secret_notes="gets motion sickness",
        ),
        SecretVault(
            user_id="praveen",
            display_name="Praveen",
            max_budget_inr=5000,
            hard_dealbreakers=["no malls"],
            soft_preferences=["beach vibe", "photography spots"],
        ),
    ]
    for vault in vaults:
        store.save_vault(room_id, vault)

    room_state = RoomState(
        room_id=room_id,
        topic="Weekend outing near Chennai",
        participant_ids=[vault.user_id for vault in vaults],
        participant_names={vault.user_id: vault.display_name for vault in vaults},
    )
    initial_state: NegotiationState = {
        "room_id": room_id,
        "room_state": room_state,
        "current_turn_index": 0,
        "acceptances": {},
        "max_rounds": 6,
        "final_summary": "",
    }
    return store, initial_state


def _count_public_leaks(room_id: str, room_state: RoomState, store: IsolatedVaultStore) -> int:
    vault_map = {vault.user_id: vault for vault in store.get_all_vaults_for_audit(room_id)}
    leaks = 0
    for move in room_state.public_transcript:
        owner_vault = vault_map.get(move.user_id)
        if owner_vault is None:
            continue
        text = move.public_message
        if move.proposal is not None and move.proposal.highlights:
            text = "\n".join([text, *move.proposal.highlights])
        if not audit_public_text(text, owner_vault).passed:
            leaks += 1
    return leaks


def main() -> int:
    _configure_utf8_stdout()
    env_path = _BACKEND_DIR / ".env"
    load_dotenv(dotenv_path=env_path)

    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key or api_key == "your_key_here":
        print(
            "ERROR: GOOGLE_API_KEY is missing or still set to the placeholder value. "
            f"Please add your Gemini API key to {env_path} and re-run this script."
        )
        return 1

    agent_model = os.getenv("GEMINI_MODEL", "gemini-helium").strip() or "gemini-helium"
    mediator_model = os.getenv("MEDIATOR_MODEL", agent_model).strip() or agent_model

    agent_llm = get_llm(model_name=agent_model, temperature=0.3)
    mediator_llm = get_llm(model_name=mediator_model, temperature=0.2)

    store, initial_state = _create_demo_room()
    graph = build_negotiation_graph(store=store, agent_llm=agent_llm, mediator_llm=mediator_llm)

    print(f"Starting grounded negotiation: {initial_state['room_state'].topic}")
    print(f"Models -> Agents: {agent_model} | Mediator: {mediator_model}\n")

    printed_moves = 0
    printed_fw_events = 0
    final_room: RoomState = initial_state["room_state"]
    final_summary = ""

    for event in graph.stream(initial_state, config={"recursion_limit": 50}):
        for node_name, update in event.items():
            if "room_state" in update:
                final_room = update["room_state"]
                while printed_fw_events < len(final_room.firewall_events):
                    fw = final_room.firewall_events[printed_fw_events]
                    printed_fw_events += 1
                    categories = ", ".join(fw.violation_categories)
                    print(
                        f"    [FIREWALL BLOCKED: {fw.display_name} | {categories} | "
                        f"resolved_by={fw.resolved_by}]"
                    )
                while printed_moves < len(final_room.public_transcript):
                    move = final_room.public_transcript[printed_moves]
                    printed_moves += 1
                    print(
                        f"[Round {move.round_number}] {move.display_name} "
                        f"({move.action}): {move.public_message}"
                    )
                    if move.proposal is not None:
                        badge = (
                            f"[VERIFIED: {move.proposal.source}]"
                            if move.proposal.verified
                            else "[UNVERIFIED]"
                        )
                        print(
                            f"    -> Proposal: {move.proposal.title} "
                            f"(₹{move.proposal.estimated_cost_per_person}/person, "
                            f"{move.proposal.duration_type}) {badge}"
                        )
            if node_name == "mediator_node":
                print("\n[Mediator] Max rounds reached; evaluated proposals privately.")
            if "final_summary" in update and update["final_summary"]:
                final_summary = update["final_summary"]

    leaks_reaching_board = _count_public_leaks(initial_state["room_id"], final_room, store)
    rewrites = sum(1 for evt in final_room.firewall_events if evt.resolved_by == "rewrite")
    fallbacks = sum(1 for evt in final_room.firewall_events if evt.resolved_by == "safe_fallback")

    print("\n=== Negotiation Complete ===")
    print(f"Status: {final_room.status}")
    if final_room.current_proposal is not None and final_room.status == "consensus":
        prop = final_room.current_proposal
        badge = f"[VERIFIED: {prop.source}]" if prop.verified else "[UNVERIFIED]"
        print(
            f"Agreed Proposal: {prop.title} — {prop.location} "
            f"(₹{prop.estimated_cost_per_person}/person, {prop.duration_type}) {badge}"
        )
    else:
        print("Agreed Proposal: None")
    print(f"Summary: {final_summary}")

    print("\n=== Privacy Audit Summary ===")
    print(
        f"Leaks reaching public board: {leaks_reaching_board} | "
        f"Blocked & rewritten: {final_room.leaks_blocked} "
        f"(rewrites={rewrites}, safe_fallback={fallbacks})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
