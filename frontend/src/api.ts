import type {
  DemoPresetSummary,
  HealthResponse,
  RevealAuditResponse,
  RoomSnapshotEvent,
  SecretVault,
} from "./types";

const RAW_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).trim();
export const API_BASE_URL = RAW_BASE_URL.replace(/\/+$/, "");

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const response = await fetch(`${API_BASE_URL}${normalizedPath}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const data = (await response.json()) as { detail?: string };
      if (typeof data.detail === "string" && data.detail.trim()) {
        detail = data.detail;
      }
    } catch {
      // Keep generic HTTP error detail.
    }
    throw new Error(detail);
  }

  return (await response.json()) as T;
}

export function getHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health");
}

export function listDemoPresets(): Promise<DemoPresetSummary[]> {
  return requestJson<DemoPresetSummary[]>("/demo/presets");
}

export function launchDemoPreset(
  presetId: string
): Promise<{ room_id: string; snapshot: RoomSnapshotEvent }> {
  return requestJson<{ room_id: string; snapshot: RoomSnapshotEvent }>(
    `/demo/${encodeURIComponent(presetId)}/launch`,
    {
      method: "POST",
      body: JSON.stringify({ auto_start: false, use_mock: false }),
    }
  );
}

export function createRoom(
  topic: string,
  maxRounds = 6
): Promise<{ room_id: string; snapshot: RoomSnapshotEvent }> {
  return requestJson<{ room_id: string; snapshot: RoomSnapshotEvent }>(
    "/rooms",
    {
      method: "POST",
      body: JSON.stringify({ topic, max_rounds: maxRounds }),
    }
  );
}

export function getRoom(roomId: string): Promise<RoomSnapshotEvent> {
  return requestJson<RoomSnapshotEvent>(
    `/rooms/${encodeURIComponent(roomId)}`
  );
}

export function submitVault(
  roomId: string,
  vault: SecretVault
): Promise<{ status: string; user_id: string; display_name: string }> {
  return requestJson<{ status: string; user_id: string; display_name: string }>(
    `/rooms/${encodeURIComponent(roomId)}/vaults`,
    {
      method: "POST",
      body: JSON.stringify(vault),
    }
  );
}

export function startNegotiation(
  roomId: string,
  useMock: boolean
): Promise<{ status: string; room_id: string }> {
  return requestJson<{ status: string; room_id: string }>(
    `/rooms/${encodeURIComponent(roomId)}/start`,
    {
      method: "POST",
      body: JSON.stringify({ use_mock: useMock }),
    }
  );
}

export function revealAudit(roomId: string): Promise<RevealAuditResponse> {
  return requestJson<RevealAuditResponse>(
    `/rooms/${encodeURIComponent(roomId)}/reveal`
  );
}

export function getRoomWsUrl(roomId: string): string {
  const wsBase = API_BASE_URL.replace(/^https:\/\//i, "wss://").replace(
    /^http:\/\//i,
    "ws://"
  );
  return `${wsBase}/ws/${encodeURIComponent(roomId)}`;
}
