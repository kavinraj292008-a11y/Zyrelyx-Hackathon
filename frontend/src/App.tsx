import { useCallback, useEffect, useRef, useState } from "react";
import {
  API_BASE_URL,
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

const MAX_BOOT_ATTEMPTS = 24;
const RETRY_DELAY_MS = 4000;

function setRoomUrlParam(roomId: string | null) {
  const url = new URL(window.location.href);
  if (roomId) {
    url.searchParams.set("room", roomId);
  } else {
    url.searchParams.delete("room");
  }
  window.history.replaceState({}, "", url.toString());
}

function formatConnectError(err: unknown): string {
  const detail = err instanceof Error ? err.message : "Network error";
  return `Could not reach backend API (${API_BASE_URL}): ${detail}. If using Brave Shields or an ad-blocker, allow cross-site requests and retry.`;
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [wakingUp, setWakingUp] = useState(true);
  const [wakeAttempt, setWakeAttempt] = useState(1);
  const [backendError, setBackendError] = useState<string | null>(null);
  const [presets, setPresets] = useState<DemoPresetSummary[]>([]);
  const [presetsLoading, setPresetsLoading] = useState(true);
  const [useMock, setUseMock] = useState(false);
  const [busyPresetId, setBusyPresetId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [session, setSession] = useState<ActiveSession | null>(null);
  const [restoringRoom, setRestoringRoom] = useState(false);

  const bootRunIdRef = useRef(0);
  const retryTimerRef = useRef<number | null>(null);
  const connectedRef = useRef(false);

  const clearRetryTimer = useCallback(() => {
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
  }, []);

  const startBootstrap = useCallback(() => {
    clearRetryTimer();
    bootRunIdRef.current += 1;
    const runId = bootRunIdRef.current;

    setBackendError(null);
    setWakingUp(true);
    setPresetsLoading(true);
    setWakeAttempt(1);

    async function restoreRoomFromUrl() {
      const urlRoom = new URLSearchParams(window.location.search).get("room");
      if (!urlRoom || bootRunIdRef.current !== runId) return;
      setRestoringRoom(true);
      try {
        const snap = await getRoom(urlRoom.toUpperCase());
        if (bootRunIdRef.current !== runId) return;
        setSession({
          roomId: snap.room_id,
          snapshot: snap,
          autoStartDemo: false,
          maxRounds: Math.max(6, snap.room_state.round_count),
        });
      } catch {
        if (bootRunIdRef.current === runId) {
          setRoomUrlParam(null);
        }
      } finally {
        if (bootRunIdRef.current === runId) {
          setRestoringRoom(false);
        }
      }
    }

    async function attemptConnect(attempt: number) {
      if (bootRunIdRef.current !== runId) return;
      setWakeAttempt(attempt);

      try {
        const healthValue = await getHealth();
        if (bootRunIdRef.current !== runId) return;

        setHealth(healthValue);
        setUseMock(!healthValue.llm_configured);
        setBackendError(null);
        connectedRef.current = true;

        try {
          const presetsValue = await listDemoPresets();
          if (bootRunIdRef.current !== runId) return;
          setPresets(presetsValue);
        } catch {
          // Keep health online even if presets need one quick retry.
          window.setTimeout(async () => {
            if (bootRunIdRef.current !== runId) return;
            try {
              const retryPresets = await listDemoPresets();
              if (bootRunIdRef.current === runId) {
                setPresets(retryPresets);
              }
            } catch {
              // Ignored; user can retry from lobby.
            }
          }, 1500);
        } finally {
          if (bootRunIdRef.current === runId) {
            setPresetsLoading(false);
            setWakingUp(false);
          }
        }

        await restoreRoomFromUrl();
      } catch (err) {
        if (bootRunIdRef.current !== runId) return;
        if (attempt < MAX_BOOT_ATTEMPTS) {
          setWakingUp(true);
          retryTimerRef.current = window.setTimeout(() => {
            attemptConnect(attempt + 1);
          }, RETRY_DELAY_MS);
        } else {
          setWakingUp(false);
          setPresetsLoading(false);
          setBackendError(formatConnectError(err));
        }
      }
    }

    attemptConnect(1);
  }, [clearRetryTimer]);

  useEffect(() => {
    startBootstrap();

    function handleOnline() {
      if (!connectedRef.current) {
        startBootstrap();
      }
    }

    function handleVisibility() {
      if (document.visibilityState === "visible" && !connectedRef.current) {
        startBootstrap();
      }
    }

    window.addEventListener("online", handleOnline);
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      bootRunIdRef.current += 1;
      clearRetryTimer();
      window.removeEventListener("online", handleOnline);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [startBootstrap, clearRetryTimer]);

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
      wakeAttempt={wakeAttempt}
      backendError={backendError}
      onRetryConnect={startBootstrap}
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
