from __future__ import annotations

import asyncio
import secrets
import threading
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import WebSocket

try:
    from .graph import NegotiationState, build_negotiation_graph
    from .models import RoomState, SealedVaultSummary, SecretVault
    from .tools import VenueGroundingService
    from .vault_store import IsolatedVaultStore
except ImportError:
    from graph import NegotiationState, build_negotiation_graph
    from models import RoomState, SealedVaultSummary, SecretVault
    from tools import VenueGroundingService
    from vault_store import IsolatedVaultStore

_ROOM_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def compute_consensus_percent(room_state: RoomState, acceptances: dict[str, str]) -> int:
    total = max(len(room_state.participant_ids), 1)
    current = room_state.current_proposal
    if current is None:
        return 0
    if room_state.status == "consensus":
        return 100
    accepted = sum(
        1 for uid in room_state.participant_ids if acceptances.get(uid) == current.proposal_id
    )
    return int((accepted / total) * 100)


class ConnectionManager:
    """Manages active WebSocket connections and ordered event replay buffers per room."""

    def __init__(self) -> None:
        self._connections: dict[str, list[WebSocket]] = {}
        self.event_history: dict[str, list[dict[str, Any]]] = {}
        self._lock = threading.RLock()

    async def connect(self, room_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        with self._lock:
            self._connections.setdefault(room_id, []).append(websocket)

    def disconnect(self, room_id: str, websocket: WebSocket) -> None:
        with self._lock:
            sockets = self._connections.get(room_id)
            if not sockets:
                return
            self._connections[room_id] = [ws for ws in sockets if ws is not websocket]
            if not self._connections[room_id]:
                self._connections.pop(room_id, None)

    def get_history(self, room_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self.event_history.get(room_id, []))

    async def broadcast(self, room_id: str, payload: dict[str, Any], record: bool = True) -> None:
        with self._lock:
            if record:
                self.event_history.setdefault(room_id, []).append(payload)
            sockets = list(self._connections.get(room_id, []))

        dead_sockets: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_json(payload)
            except Exception:
                dead_sockets.append(ws)

        if dead_sockets:
            with self._lock:
                remaining = [ws for ws in self._connections.get(room_id, []) if ws not in dead_sockets]
                if remaining:
                    self._connections[room_id] = remaining
                else:
                    self._connections.pop(room_id, None)


@dataclass
class RoomRecord:
    """Internal server record combining public board state and isolated vault store."""

    room_id: str
    room_state: RoomState
    vault_store: IsolatedVaultStore = field(default_factory=IsolatedVaultStore)
    acceptances: dict[str, str] = field(default_factory=dict)
    max_rounds: int = 6
    preset_id: Optional[str] = None
    final_summary: str = ""


class RoomManager:
    """Thread-safe room registry and non-blocking LangGraph WebSocket streamer."""

    def __init__(self, venue_service: Optional[VenueGroundingService] = None) -> None:
        self._rooms: dict[str, RoomRecord] = {}
        self._lock = threading.RLock()
        self.running_rooms: set[str] = set()
        self.final_summaries: dict[str, str] = {}
        self.connections = ConnectionManager()
        self._venue_service = venue_service
        self._background_tasks: set[asyncio.Task[None]] = set()

    @property
    def event_history(self) -> dict[str, list[dict[str, Any]]]:
        return self.connections.event_history

    def _generate_room_id(self) -> str:
        with self._lock:
            while True:
                code = "".join(secrets.choice(_ROOM_CODE_ALPHABET) for _ in range(6))
                if code not in self._rooms:
                    return code

    def create_room(
        self,
        topic: str,
        max_rounds: int = 6,
        preset_id: Optional[str] = None,
    ) -> RoomRecord:
        room_id = self._generate_room_id()
        record = RoomRecord(
            room_id=room_id,
            room_state=RoomState(room_id=room_id, topic=topic.strip()),
            max_rounds=max_rounds,
            preset_id=preset_id,
        )
        with self._lock:
            self._rooms[room_id] = record
            self.final_summaries[room_id] = ""
            self.connections.event_history.setdefault(room_id, [])
        return record

    def get_room(self, room_id: str) -> RoomRecord:
        with self._lock:
            if room_id not in self._rooms:
                raise KeyError(f"Room {room_id!r} not found.")
            return self._rooms[room_id]

    def room_exists(self, room_id: str) -> bool:
        with self._lock:
            return room_id in self._rooms

    def add_vault(self, room_id: str, vault: SecretVault) -> None:
        with self._lock:
            record = self.get_room(room_id)
            if room_id in self.running_rooms or record.room_state.status != "waiting":
                raise RuntimeError("Cannot seal new vaults after negotiation has started.")

            record.vault_store.save_vault(room_id, vault)
            if vault.user_id not in record.room_state.participant_ids:
                record.room_state.participant_ids.append(vault.user_id)
            record.room_state.participant_names[vault.user_id] = vault.display_name

    def build_snapshot(self, room_id: str) -> dict[str, Any]:
        with self._lock:
            record = self.get_room(room_id)
            room_state = record.room_state.model_copy(deep=True)
            acceptances = dict(record.acceptances)
            final_summary = self.final_summaries.get(room_id, record.final_summary)
            sealed_vaults = [
                SealedVaultSummary(
                    user_id=uid,
                    display_name=room_state.participant_names.get(uid, uid),
                    vault_locked=True,
                ).model_dump(mode="json")
                for uid in room_state.participant_ids
            ]

        can_reveal = room_state.status in ("consensus", "deadlocked")
        return {
            "type": "room_snapshot",
            "room_id": room_id,
            "room_state": room_state.model_dump(mode="json"),
            "sealed_vaults": sealed_vaults,
            "consensus_percent": compute_consensus_percent(room_state, acceptances),
            "final_summary": final_summary,
            "can_reveal": can_reveal,
        }

    def schedule_negotiation(
        self,
        room_id: str,
        agent_llm: Any,
        mediator_llm: Any = None,
    ) -> asyncio.Task[None]:
        task = asyncio.create_task(
            self.run_negotiation_task(
                room_id=room_id,
                agent_llm=agent_llm,
                mediator_llm=mediator_llm,
            )
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    def reserve_start(self, room_id: str) -> None:
        with self._lock:
            record = self.get_room(room_id)
            if room_id in self.running_rooms:
                raise RuntimeError("Negotiation is already running for this room.")
            if record.room_state.status in ("consensus", "deadlocked"):
                raise RuntimeError("Negotiation has already finished for this room.")
            if len(record.room_state.participant_ids) < 2:
                raise ValueError("At least 2 sealed participant vaults are required to start.")
            self.running_rooms.add(room_id)

    def release_start(self, room_id: str) -> None:
        with self._lock:
            self.running_rooms.discard(room_id)

    async def run_negotiation_task(
        self,
        room_id: str,
        agent_llm: Any,
        mediator_llm: Any = None,
    ) -> None:
        loop = asyncio.get_running_loop()
        event_queue: asyncio.Queue[Optional[dict[str, Any]]] = asyncio.Queue()

        def emit_from_thread(payload: Optional[dict[str, Any]]) -> None:
            loop.call_soon_threadsafe(event_queue.put_nowait, payload)

        worker: Optional[asyncio.Task[None]] = None
        try:
            with self._lock:
                record = self.get_room(room_id)
                store = record.vault_store
                room_state_init = record.room_state.model_copy(deep=True)
                room_state_init.status = "negotiating"
                record.room_state = room_state_init.model_copy(deep=True)
                initial_state: NegotiationState = {
                    "room_id": room_id,
                    "room_state": room_state_init,
                    "current_turn_index": 0,
                    "acceptances": dict(record.acceptances),
                    "max_rounds": record.max_rounds,
                    "final_summary": "",
                }
                participant_ids = list(room_state_init.participant_ids)
                participant_names = dict(room_state_init.participant_names)
                max_rounds = record.max_rounds
                self.running_rooms.add(room_id)

            def _run_graph_sync() -> None:
                try:
                    graph = build_negotiation_graph(
                        store=store,
                        agent_llm=agent_llm,
                        mediator_llm=mediator_llm,
                        venue_service=self._venue_service,
                    )

                    current_room = initial_state["room_state"]
                    current_acceptances = dict(initial_state["acceptances"])
                    current_turn_index = initial_state["current_turn_index"]
                    final_summary = ""
                    seen_moves = len(current_room.public_transcript)
                    seen_fw_events = len(current_room.firewall_events)

                    first_uid = participant_ids[current_turn_index]
                    emit_from_thread(
                        {
                            "type": "agent_thinking",
                            "room_id": room_id,
                            "round_number": current_room.round_count + 1,
                            "user_id": first_uid,
                            "display_name": participant_names.get(first_uid, first_uid),
                        }
                    )

                    for step in graph.stream(
                        initial_state,
                        config={"recursion_limit": max(50, max_rounds * max(len(participant_ids), 1) + 20)},
                    ):
                        for node_name, update in step.items():
                            if "room_state" in update:
                                current_room = update["room_state"]
                            if "acceptances" in update:
                                current_acceptances = dict(update["acceptances"])
                            if "current_turn_index" in update:
                                current_turn_index = int(update["current_turn_index"])
                            if "final_summary" in update and update["final_summary"]:
                                final_summary = str(update["final_summary"])

                            with self._lock:
                                record.room_state = current_room.model_copy(deep=True)
                                record.acceptances = dict(current_acceptances)
                                record.final_summary = final_summary
                                self.final_summaries[room_id] = final_summary

                            while seen_fw_events < len(current_room.firewall_events):
                                fw_event = current_room.firewall_events[seen_fw_events]
                                seen_fw_events += 1
                                emit_from_thread(
                                    {
                                        "type": "firewall_blocked",
                                        "room_id": room_id,
                                        "event": fw_event.model_dump(mode="json"),
                                        "leaks_blocked": current_room.leaks_blocked,
                                    }
                                )

                            while seen_moves < len(current_room.public_transcript):
                                move = current_room.public_transcript[seen_moves]
                                seen_moves += 1
                                emit_from_thread(
                                    {
                                        "type": "move_posted",
                                        "room_id": room_id,
                                        "move": move.model_dump(mode="json"),
                                        "current_proposal": (
                                            current_room.current_proposal.model_dump(mode="json")
                                            if current_room.current_proposal is not None
                                            else None
                                        ),
                                        "acceptances": dict(current_acceptances),
                                        "consensus_percent": compute_consensus_percent(
                                            current_room, current_acceptances
                                        ),
                                        "round_count": current_room.round_count,
                                    }
                                )

                            if node_name == "agent_turn":
                                cur_prop = current_room.current_proposal
                                unanimous = (
                                    cur_prop is not None
                                    and bool(participant_ids)
                                    and all(
                                        current_acceptances.get(uid) == cur_prop.proposal_id
                                        for uid in participant_ids
                                    )
                                )
                                if not unanimous:
                                    if current_room.round_count >= max_rounds:
                                        emit_from_thread(
                                            {
                                                "type": "mediating_started",
                                                "room_id": room_id,
                                                "message": (
                                                    "Round limit reached. Mediator is privately scoring "
                                                    "proposals for max-min fairness..."
                                                ),
                                            }
                                        )
                                    else:
                                        next_uid = participant_ids[current_turn_index]
                                        emit_from_thread(
                                            {
                                                "type": "agent_thinking",
                                                "room_id": room_id,
                                                "round_number": current_room.round_count + 1,
                                                "user_id": next_uid,
                                                "display_name": participant_names.get(next_uid, next_uid),
                                            }
                                        )

                    final_proposal = (
                        current_room.current_proposal.model_dump(mode="json")
                        if (
                            current_room.current_proposal is not None
                            and current_room.status == "consensus"
                        )
                        else None
                    )
                    if current_room.status == "deadlocked" and not final_summary:
                        final_summary = (
                            "No valid proposal satisfied every participant's private constraints. "
                            "Hard constraints were protected without exposing any secret details."
                        )
                    emit_from_thread(
                        {
                            "type": "negotiation_complete",
                            "room_id": room_id,
                            "status": current_room.status,
                            "final_proposal": final_proposal,
                            "final_summary": final_summary,
                            "leaks_blocked": current_room.leaks_blocked,
                            "can_reveal": True,
                        }
                    )
                except Exception as exc:
                    with self._lock:
                        if record.room_state.status not in ("consensus", "deadlocked"):
                            reverted = record.room_state.model_copy(deep=True)
                            reverted.status = "waiting"
                            record.room_state = reverted
                    emit_from_thread(
                        {
                            "type": "error",
                            "room_id": room_id,
                            "message": f"Negotiation failed: {exc}",
                        }
                    )
                finally:
                    emit_from_thread(None)

            worker = asyncio.create_task(asyncio.to_thread(_run_graph_sync))
            while True:
                payload = await event_queue.get()
                if payload is None:
                    break
                await self.connections.broadcast(room_id, payload)
            await worker
        except Exception as exc:
            await self.connections.broadcast(
                room_id,
                {
                    "type": "error",
                    "room_id": room_id,
                    "message": f"Negotiation failed: {exc}",
                },
            )
        finally:
            if worker is not None and not worker.done():
                worker.cancel()
            self.release_start(room_id)
