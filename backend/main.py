from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

_BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=_BACKEND_DIR / ".env")

try:
    from .agents import get_llm
    from .demo_presets import build_mock_demo_llm, get_preset, list_preset_summaries
    from .firewall import audit_public_text
    from .models import (
        CreateRoomRequest,
        DemoPresetSummary,
        LaunchDemoRequest,
        RevealAuditResponse,
        SecretVault,
        StartNegotiationRequest,
        VaultRevealItem,
    )
    from .room_manager import RoomManager
except ImportError:
    from agents import get_llm
    from demo_presets import build_mock_demo_llm, get_preset, list_preset_summaries
    from firewall import audit_public_text
    from models import (
        CreateRoomRequest,
        DemoPresetSummary,
        LaunchDemoRequest,
        RevealAuditResponse,
        SecretVault,
        StartNegotiationRequest,
        VaultRevealItem,
    )
    from room_manager import RoomManager


def parse_cors_origins(raw: Optional[str]) -> list[str]:
    """Normalize CORS_ORIGINS from empty, '*', or comma-separated URLs."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return ["http://localhost:5173", "http://localhost:3000", "*"]
    origins = [origin.strip().rstrip("/") for origin in cleaned.split(",") if origin.strip()]
    if not origins:
        return ["http://localhost:5173", "http://localhost:3000", "*"]
    if "*" in origins:
        return ["*"]
    return origins


def _resolve_cors_origins() -> list[str]:
    return parse_cors_origins(os.getenv("CORS_ORIGINS"))


def _llm_is_configured() -> bool:
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    return bool(api_key and api_key != "your_key_here")


def _active_venue_provider() -> str:
    if os.getenv("TAVILY_API_KEY", "").strip():
        return "tavily"
    if os.getenv("GOOGLE_PLACES_API_KEY", "").strip():
        return "google_places"
    return "local_cache"


def _resolve_llms(use_mock: bool, preset_id: Optional[str]) -> tuple[Any, Any]:
    if use_mock:
        mock_llm = build_mock_demo_llm(preset_id or "coastal_weekend")
        return mock_llm, mock_llm

    if not _llm_is_configured():
        raise HTTPException(
            status_code=400,
            detail=(
                "GOOGLE_API_KEY is not configured. Add it to backend/.env or start "
                "negotiation with use_mock=true for offline demo mode."
            ),
        )
    agent_model = os.getenv("GEMINI_MODEL", "gemini-helium").strip() or "gemini-helium"
    mediator_model = os.getenv("MEDIATOR_MODEL", agent_model).strip() or agent_model
    return (
        get_llm(model_name=agent_model, temperature=0.3),
        get_llm(model_name=mediator_model, temperature=0.2),
    )


app = FastAPI(title="Secret-Budget Group Planner API", version="0.4.0")

_cors_origins = _resolve_cors_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=("*" not in _cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)

room_manager = RoomManager()


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "name": "Secret-Budget Group Planner API",
        "status": "ok",
        "docs": "/docs",
        "health": "/health",
        "demo_presets": "/demo/presets",
    }


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "llm_configured": _llm_is_configured(),
        "venue_provider": _active_venue_provider(),
    }


@app.get("/demo/presets", response_model=list[DemoPresetSummary])
def get_demo_presets() -> list[DemoPresetSummary]:
    return list_preset_summaries()


@app.post("/demo/{preset_id}/launch")
async def launch_demo_preset(
    preset_id: str,
    payload: Optional[LaunchDemoRequest] = None,
) -> dict[str, Any]:
    try:
        preset = get_preset(preset_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    options = payload or LaunchDemoRequest()
    agent_llm: Any = None
    mediator_llm: Any = None
    if options.auto_start:
        agent_llm, mediator_llm = _resolve_llms(options.use_mock, preset.preset_id)

    record = room_manager.create_room(
        topic=preset.topic,
        max_rounds=preset.max_rounds,
        preset_id=preset.preset_id,
    )
    for vault in preset.vaults:
        room_manager.add_vault(record.room_id, vault)

    if options.auto_start:
        room_manager.reserve_start(record.room_id)
        room_manager.schedule_negotiation(
            room_id=record.room_id,
            agent_llm=agent_llm,
            mediator_llm=mediator_llm,
        )

    return {
        "room_id": record.room_id,
        "snapshot": room_manager.build_snapshot(record.room_id),
    }


@app.post("/rooms")
def create_room(payload: CreateRoomRequest) -> dict[str, Any]:
    record = room_manager.create_room(topic=payload.topic, max_rounds=payload.max_rounds)
    return {
        "room_id": record.room_id,
        "snapshot": room_manager.build_snapshot(record.room_id),
    }


@app.get("/rooms/{room_id}")
def get_room_snapshot(room_id: str) -> dict[str, Any]:
    try:
        return room_manager.build_snapshot(room_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/rooms/{room_id}/vaults")
async def seal_vault(room_id: str, vault: SecretVault) -> dict[str, Any]:
    try:
        room_manager.add_vault(room_id, vault)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    snapshot = room_manager.build_snapshot(room_id)
    await room_manager.connections.broadcast(room_id, snapshot, record=False)
    return {
        "status": "sealed",
        "user_id": vault.user_id,
        "display_name": vault.display_name,
    }


@app.post("/rooms/{room_id}/start")
async def start_negotiation(
    room_id: str,
    payload: Optional[StartNegotiationRequest] = None,
) -> dict[str, Any]:
    if not room_manager.room_exists(room_id):
        raise HTTPException(status_code=404, detail=f"Room {room_id!r} not found.")

    record = room_manager.get_room(room_id)
    options = payload or StartNegotiationRequest()
    agent_llm, mediator_llm = _resolve_llms(options.use_mock, record.preset_id)

    try:
        room_manager.reserve_start(room_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    room_manager.schedule_negotiation(
        room_id=room_id,
        agent_llm=agent_llm,
        mediator_llm=mediator_llm,
    )
    return {"status": "started", "room_id": room_id}


@app.get("/rooms/{room_id}/reveal", response_model=RevealAuditResponse)
def reveal_room_audit(room_id: str) -> RevealAuditResponse:
    try:
        record = room_manager.get_room(room_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    room_state = record.room_state.model_copy(deep=True)
    if room_state.status not in ("consensus", "deadlocked"):
        raise HTTPException(
            status_code=403,
            detail="Vault reveal is locked until negotiation reaches consensus or deadlock.",
        )

    final_proposal = (
        room_state.current_proposal.model_copy(deep=True)
        if (room_state.current_proposal is not None and room_state.status == "consensus")
        else None
    )
    vaults_by_user = {
        vault.user_id: vault for vault in record.vault_store.get_all_vaults_for_audit(room_id)
    }

    participants: list[VaultRevealItem] = []
    for uid in room_state.participant_ids:
        vault = vaults_by_user.get(uid)
        if vault is None:
            continue
        leaks_found = 0
        for move in room_state.public_transcript:
            if move.user_id != uid:
                continue
            combined = move.public_message
            if move.proposal is not None and move.proposal.highlights:
                combined = "\n".join([combined, *move.proposal.highlights])
            if not audit_public_text(combined, vault).passed:
                leaks_found += 1

        budget_respected = (
            True
            if final_proposal is None
            else final_proposal.estimated_cost_per_person <= vault.max_budget_inr
        )
        participants.append(
            VaultRevealItem(
                vault=vault,
                budget_respected=budget_respected,
                public_leaks_found=leaks_found,
            )
        )

    return RevealAuditResponse(
        room_id=room_id,
        status=room_state.status,
        final_proposal=final_proposal,
        leaks_blocked=room_state.leaks_blocked,
        zero_leaks_verified=all(item.public_leaks_found == 0 for item in participants),
        participants=participants,
    )


@app.websocket("/ws/{room_id}")
async def room_websocket(websocket: WebSocket, room_id: str) -> None:
    if not room_manager.room_exists(room_id):
        await websocket.close(code=4404, reason="Room not found")
        return

    await room_manager.connections.connect(room_id, websocket)
    try:
        await websocket.send_json(room_manager.build_snapshot(room_id))
        for past_event in room_manager.connections.get_history(room_id):
            await websocket.send_json(past_event)

        while True:
            message = await websocket.receive_text()
            if message.strip().lower() == "ping":
                await websocket.send_json({"type": "pong", "room_id": room_id})
    except WebSocketDisconnect:
        pass
    finally:
        room_manager.connections.disconnect(room_id, websocket)
