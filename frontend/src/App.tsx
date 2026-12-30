import { useEffect, useState } from "react";
import {
  createRoom,
  getHealth,
  getRoom,
  launchDemoPreset,
  listDemoPresets,
} from "./api";
import ArenaView from "./components/ArenaView";
import LandingView from "./components/LandingView";
import type {
  DemoPresetSummary,
  HealthResponse,
  RoomSnapshotEvent,
} from "./types";

interface ActiveSession {
  roomId: string;
  snapshot: RoomSnapshotEvent;
  autoStartDemo: boolean;
  maxRounds: number;
}

function setRoomUrlParam(roomId: string | null) {
  const url = new URL(window.location.href);
  if (roomId) {
    url.searchParams.set("room", roomId);
  } else {
    url.searchParams.delete("room");
  }
  window.history.replaceState({}, "", url.toString());
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [wakingUp, setWakingUp] = useState(true);
  const [backendError, setBackendError] = useState<string | null>(null);
  const [presets, setPresets] = useState<DemoPresetSummary[]>([]);
  const [presetsLoading, setPresetsLoading] = useState(true);
  const [useMock, setUseMock] = useState(false);
  const [busyPresetId, setBusyPresetId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [session, setSession] = useState<ActiveSession | null>(null);
  const [restoringRoom, setRestoringRoom] = useState(false);

  useEffect(() => {
    let active = true;
    let retryTimer: number | null = null;
    const MAX_ATTEMPTS = 10;
    const RETRY_DELAY_MS = 4000;

    async function restoreRoomFromUrl() {
      const urlRoom = new URLSearchParams(window.location.search).get("room");
      if (!urlRoom || !active) return;
      setRestoringRoom(true);
      try {
        const snap = await getRoom(urlRoom.toUpperCase());
        if (!active) return;
        setSession({
          roomId: snap.room_id,
          snapshot: snap,
          autoStartDemo: false,
          maxRounds: Math.max(6, snap.room_state.round_count),
        });
      } catch {
        if (active) {
          setRoomUrlParam(null);
        }
      } finally {
        if (active) {
          setRestoringRoom(false);
        }
      }
    }

    async function bootstrap(attempt: number) {
      try {
        const [healthValue, presetsValue] = await Promise.all([
          getHealth(),
          listDemoPresets(),
        ]);
        if (!active) return;
        setHealth(healthValue);
        setUseMock(!healthValue.llm_configured);
        setPresets(presetsValue);
        setPresetsLoading(false);
        setWakingUp(false);
        setBackendError(null);
        await restoreRoomFromUrl();
      } catch {
        if (!active) return;
        if (attempt < MAX_ATTEMPTS) {
          setWakingUp(true);
          retryTimer = window.setTimeout(() => {
            bootstrap(attempt + 1);
          }, RETRY_DELAY_MS);
        } else {
          setWakingUp(false);
          setPresetsLoading(false);
          setBackendError(
            "Could not reach the backend API. Confirm FastAPI is running and refresh."
          );
        }
      }
    }

    bootstrap(1);
    return () => {
      active = false;
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer);
      }
    };
  }, []);

  async function handleLaunchPreset(presetId: string) {
    setActionError(null);
    setBusyPresetId(presetId);
    try {
      const { room_id, snapshot } = await launchDemoPreset(presetId);
      setRoomUrlParam(room_id);
      setSession({
        roomId: room_id,
        snapshot,
        autoStartDemo: true,
        maxRounds: presetId === "deadlock_mediator" ? 2 : 6,
      });
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to launch demo preset."
      );
    } finally {
      setBusyPresetId(null);
    }
  }

  async function handleCreateRoom(topic: string) {
    setActionError(null);
    try {
      const { room_id, snapshot } = await createRoom(topic, 6);
      setRoomUrlParam(room_id);
      setSession({
        roomId: room_id,
        snapshot,
        autoStartDemo: false,
        maxRounds: 6,
      });
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to create room."
      );
    }
  }

  async function handleJoinRoom(roomCode: string) {
    setActionError(null);
    try {
      const snapshot = await getRoom(roomCode);
      setRoomUrlParam(snapshot.room_id);
      setSession({
        roomId: snapshot.room_id,
        snapshot,
        autoStartDemo: false,
        maxRounds: Math.max(6, snapshot.room_state.round_count),
      });
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : `Room ${roomCode} not found.`
      );
    }
  }

  function handleBackToLobby() {
    setRoomUrlParam(null);
    setSession(null);
    setActionError(null);
  }

  if (restoringRoom) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#E9E0C7] text-[#292D27]">
        <p className="font-mono text-xs uppercase tracking-wider text-[#5A5F55]">
          Opening room…
        </p>
      </div>
    );
  }

  if (session) {
    return (
      <ArenaView
        key={session.roomId}
        roomId={session.roomId}
        initialSnapshot={session.snapshot}
        autoStartDemo={session.autoStartDemo}
        useMock={useMock}
        maxRounds={session.maxRounds}
        onBack={handleBackToLobby}
      />
    );
  }

  return (
    <LandingView
      health={health}
      wakingUp={wakingUp}
      backendError={backendError}
      presets={presets}
      presetsLoading={presetsLoading}
      useMock={useMock}
      onToggleMock={setUseMock}
      busyPresetId={busyPresetId}
      actionError={actionError}
      onLaunchPreset={handleLaunchPreset}
      onCreateRoom={handleCreateRoom}
      onJoinRoom={handleJoinRoom}
    />
  );
}
