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

const DEFAULT_TIMEOUT_MS = 15000;

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  timeoutMs = DEFAULT_TIMEOUT_MS
): Promise<T> {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const hasBody = init?.body !== undefined && init?.body !== null;
  const headers = new Headers(init?.headers);
  // Only set Content-Type when sending a body so GET requests stay simple CORS
  // requests without triggering unnecessary OPTIONS preflights.
  if (hasBody && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${normalizedPath}`, {
      ...init,
      headers,
      signal: init?.signal ?? controller.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error(`Timed out connecting to ${API_BASE_URL}`);
    }
    throw err;
  } finally {
    window.clearTimeout(timeoutId);
  }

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

  const contentType = response.headers.get("content-type") || "";
  if (!contentType.toLowerCase().includes("application/json")) {
    throw new Error(`Expected JSON from ${API_BASE_URL}${normalizedPath}`);
  }

  return (await response.json()) as T;
}

export function getHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", undefined, 12000);
}

export function listDemoPresets(): Promise<DemoPresetSummary[]> {
  return requestJson<DemoPresetSummary[]>("/demo/presets", undefined, 15000);
}

export function launchDemoPreset(
  presetId: string
): Promise<{ room_id: string; snapshot: RoomSnapshotEvent }> {
  return requestJson<{ room_id: string; snapshot: RoomSnapshotEvent }>(
    `/demo/${encodeURIComponent(presetId)}/launch`,
    {
      method: "POST",
      body: JSON.stringify({ auto_start: false, use_mock: false }),
    },
    20000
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
    },
    20000
  );
}

export function getRoom(roomId: string): Promise<RoomSnapshotEvent> {
  return requestJson<RoomSnapshotEvent>(
    `/rooms/${encodeURIComponent(roomId)}`,
    undefined,
    15000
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
    },
    20000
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
    },
    25000
  );
}

export function revealAudit(roomId: string): Promise<RevealAuditResponse> {
  return requestJson<RevealAuditResponse>(
    `/rooms/${encodeURIComponent(roomId)}/reveal`,
    undefined,
    20000
  );
}

export function getRoomWsUrl(roomId: string): string {
  const wsBase = API_BASE_URL.replace(/^https:\/\//i, "wss://").replace(
    /^http:\/\//i,
    "ws://"
  );
  return `${wsBase}/ws/${encodeURIComponent(roomId)}`;
}
