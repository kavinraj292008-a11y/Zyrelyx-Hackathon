import { useState, type FormEvent } from "react";
import { ArrowRight } from "lucide-react";
import type { DemoPresetSummary, HealthResponse } from "../types";

interface LandingViewProps {
  health: HealthResponse | null;
  wakingUp: boolean;
  wakeAttempt: number;
  backendError: string | null;
  onRetryConnect: () => void;
  presets: DemoPresetSummary[];
  presetsLoading: boolean;
  useMock: boolean;
  onToggleMock: (next: boolean) => void;
  busyPresetId: string | null;
  actionError: string | null;
  onLaunchPreset: (presetId: string) => void;
  onCreateRoom: (topic: string) => Promise<void>;
  onJoinRoom: (roomCode: string) => Promise<void>;
}

export default function LandingView({
  health,
  wakingUp,
  wakeAttempt,
  backendError,
  onRetryConnect,
  presets,
  presetsLoading,
  useMock,
  onToggleMock,
  busyPresetId,
  actionError,
  onLaunchPreset,
  onCreateRoom,
  onJoinRoom,
}: LandingViewProps) {
  const [roomTab, setRoomTab] = useState<"create" | "join">("create");
  const [topic, setTopic] = useState("");
  const [joinCode, setJoinCode] = useState("");
  const [creating, setCreating] = useState(false);
  const [joining, setJoining] = useState(false);

  async function handleCreateSubmit(event: FormEvent) {
    event.preventDefault();
    const cleaned = topic.trim();
    if (!cleaned || creating) return;
    setCreating(true);
    try {
      await onCreateRoom(cleaned);
    } finally {
      setCreating(false);
    }
  }

  async function handleJoinSubmit(event: FormEvent) {
    event.preventDefault();
    const cleaned = joinCode.trim().toUpperCase();
    if (!cleaned || joining) return;
    setJoining(true);
    try {
      await onJoinRoom(cleaned);
    } finally {
      setJoining(false);
    }
  }

  const createDisabled = creating || !topic.trim();
  const joinDisabled = joining || !joinCode.trim();

  return (
    <div className="min-h-screen bg-[#E9E0C7] text-[#292D27]">
      <header className="rule-b bg-[#E9E0C7]">
        <div className="mx-auto flex h-14 max-w-[1360px] items-center justify-between px-6 lg:px-10">
          <div className="flex items-center gap-2.5">
            <span className="font-serif text-[24px] font-semibold tracking-tight text-[#292D27]">
              BlameMyBot
            </span>
            <span className="h-2 w-2 bg-[#C1A33A]" aria-hidden="true" />
          </div>

          <div className="flex items-center gap-2 font-mono text-xs text-[#5A5F55]">
            {health ? (
              <>
                <span
                  className={`h-2 w-2 rounded-full ${
                    health.llm_configured ? "bg-[#3A543B]" : "bg-[#C1A33A]"
                  }`}
                  aria-hidden="true"
                />
                <span className="text-[#292D27]">
                  {health.llm_configured
                    ? "Live Gemini Ready"
                    : "Simulated Mode"}
                </span>
              </>
            ) : wakingUp ? (
              <>
                <span
                  className="pulse-dot h-2 w-2 rounded-full bg-[#C1A33A]"
                  aria-hidden="true"
                />
                <span>
                  {wakeAttempt > 1
                    ? `Waking server (retry ${wakeAttempt})…`
                    : "Waking server (~30s)…"}
                </span>
              </>
            ) : (
              <>
                <span
                  className="h-2 w-2 rounded-full bg-[#9E472A]"
                  aria-hidden="true"
                />
                <span className="text-[#9E472A]">Backend offline</span>
                <button
                  type="button"
                  onClick={onRetryConnect}
                  className="ml-1 font-semibold text-[#292D27] underline underline-offset-2 hover:text-[#3A543B]"
                >
                  Retry
                </button>
              </>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-[1360px] grid-cols-1 gap-12 overflow-x-clip px-6 py-12 lg:min-h-[calc(100vh-3.5rem)] lg:grid-cols-[minmax(0,42%)_minmax(0,58%)] lg:items-center lg:gap-12 lg:px-10 lg:py-10">
        <section className="flex min-w-0 flex-col justify-center">
          <h1 className="font-serif text-[clamp(2.8rem,4.6vw,4.25rem)] font-medium leading-[1.03] tracking-tight text-[#292D27]">
            Let your bot say <em className="font-serif italic">no.</em>
          </h1>

          <p className="mt-5 max-w-md text-[16px] leading-relaxed text-[#5A5F55]">
            Private agents negotiate group plans without exposing your budget or
            dealbreakers.
          </p>

          {(backendError || actionError) && (
            <div
              role="alert"
              className="mt-6 flex flex-wrap items-center justify-between gap-3 border-l-[3px] border-[#9E472A] bg-[#F3ECDA] px-4 py-2.5 text-sm text-[#9E472A]"
            >
              <span className="min-w-0 flex-1">{actionError ?? backendError}</span>
              {backendError && !actionError && (
                <button
                  type="button"
                  onClick={onRetryConnect}
                  className="shrink-0 bg-[#292D27] px-3 py-1 font-mono text-xs font-medium text-[#E9E0C7] hover:bg-[#3A543B]"
                >
                  Retry now
                </button>
              )}
            </div>
          )}

          <div className="rule-t mt-9 pt-6">
            <div
              role="tablist"
              aria-label="Room entry"
              className="flex items-center gap-6"
            >
              <button
                type="button"
                role="tab"
                aria-selected={roomTab === "create"}
                onClick={() => setRoomTab("create")}
                className={`border-b-2 pb-1.5 font-mono text-xs uppercase tracking-wider transition-colors ${
                  roomTab === "create"
                    ? "border-[#292D27] font-semibold text-[#292D27]"
                    : "border-transparent text-[#5A5F55] hover:text-[#292D27]"
                }`}
              >
                Create Room
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={roomTab === "join"}
                onClick={() => setRoomTab("join")}
                className={`border-b-2 pb-1.5 font-mono text-xs uppercase tracking-wider transition-colors ${
                  roomTab === "join"
                    ? "border-[#292D27] font-semibold text-[#292D27]"
                    : "border-transparent text-[#5A5F55] hover:text-[#292D27]"
                }`}
              >
                Join by Code
              </button>
            </div>

            {roomTab === "create" ? (
              <form
                onSubmit={handleCreateSubmit}
                className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-end"
              >
                <input
                  id="room-topic"
                  type="text"
                  aria-label="Room topic"
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder="Saturday dinner in Chennai"
                  className="min-w-0 flex-1 border-0 border-b border-[#292D27]/35 bg-[#F3ECDA] px-3 py-2.5 text-[15px] text-[#292D27] placeholder-[#5A5F55]/65 focus:border-[#292D27] focus:outline-none"
                  required
                />
                <button
                  type="submit"
                  disabled={createDisabled}
                  className={`inline-flex shrink-0 items-center justify-center gap-2 px-5 py-2.5 text-sm font-medium transition-colors ${
                    createDisabled
                      ? "cursor-not-allowed bg-[#292D27]/20 text-[#292D27]/55"
                      : "cursor-pointer bg-[#292D27] text-[#E9E0C7] hover:bg-[#3A543B]"
                  }`}
                >
                  {creating ? "Creating…" : "Create"}
                  <ArrowRight className="h-4 w-4" />
                </button>
              </form>
            ) : (
              <form
                onSubmit={handleJoinSubmit}
                className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-end"
              >
                <input
                  id="room-code"
                  type="text"
                  aria-label="Room code"
                  maxLength={10}
                  value={joinCode}
                  onChange={(e) => setJoinCode(e.target.value.toUpperCase())}
                  placeholder="PLAN42"
                  className="min-w-0 flex-1 border-0 border-b border-[#292D27]/35 bg-[#F3ECDA] px-3 py-2.5 font-mono text-[15px] uppercase tracking-[0.2em] text-[#292D27] placeholder-[#5A5F55]/65 focus:border-[#292D27] focus:outline-none"
                  required
                />
                <button
                  type="submit"
                  disabled={joinDisabled}
                  className={`inline-flex shrink-0 items-center justify-center gap-2 px-5 py-2.5 text-sm font-medium transition-colors ${
                    joinDisabled
                      ? "cursor-not-allowed bg-[#292D27]/20 text-[#292D27]/55"
                      : "cursor-pointer bg-[#292D27] text-[#E9E0C7] hover:bg-[#3A543B]"
                  }`}
                >
                  {joining ? "Joining…" : "Enter"}
                  <ArrowRight className="h-4 w-4" />
                </button>
              </form>
            )}
          </div>
        </section>

        <section
          aria-labelledby="demo-ledger-heading"
          className="flex min-w-0 flex-col justify-center"
        >
          <div className="rule-b flex flex-wrap items-center justify-between gap-3 pb-3.5">
            <h2
              id="demo-ledger-heading"
              className="font-mono text-[11px] font-semibold uppercase tracking-[0.18em] text-[#5A5F55]"
            >
              Instant Demo Dossiers
            </h2>

            <div
              role="group"
              aria-label="Execution mode"
              className="rule-all inline-flex rounded-sm bg-[#F3ECDA] p-0.5 font-mono text-[11px]"
            >
              <button
                type="button"
                onClick={() => onToggleMock(false)}
                className={`px-3 py-1 transition-colors ${
                  !useMock
                    ? "bg-[#292D27] font-semibold text-[#E9E0C7]"
                    : "bg-transparent text-[#5A5F55] hover:text-[#292D27]"
                }`}
              >
                Live Gemini
              </button>
              <button
                type="button"
                onClick={() => onToggleMock(true)}
                className={`px-3 py-1 transition-colors ${
                  useMock
                    ? "bg-[#292D27] font-semibold text-[#E9E0C7]"
                    : "bg-transparent text-[#5A5F55] hover:text-[#292D27]"
                }`}
              >
                Simulated
              </button>
            </div>
          </div>

          {presetsLoading ? (
            <div className="divide-y divide-[rgba(41,45,39,0.18)]">
              {[0, 1, 2].map((idx) => (
                <div key={idx} className="h-28 animate-pulse py-6" />
              ))}
            </div>
          ) : presets.length === 0 ? (
            <p className="rule-b py-8 font-mono text-xs text-[#5A5F55]">
              Waiting for demo dossiers from the API server.
            </p>
          ) : (
            <ol className="rule-b divide-y divide-[rgba(41,45,39,0.18)]">
              {presets.map((preset, index) => {
                const num = String(index + 1).padStart(2, "0");
                const isBusy = busyPresetId === preset.preset_id;
                const siblingBusy = busyPresetId !== null && !isBusy;
                return (
                  <li
                    key={preset.preset_id}
                    className="flex flex-col gap-4 px-2 py-6 transition-colors hover:bg-[#F3ECDA] sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="flex min-w-0 items-start gap-4">
                      <span className="mt-1 shrink-0 font-mono text-xs font-medium text-[#5A5F55]">
                        {num}
                      </span>
                      <div className="min-w-0">
                        <h3 className="font-serif text-[22px] font-medium leading-snug text-[#292D27]">
                          {preset.title}
                        </h3>
                        <p className="mt-1 max-w-lg text-[15px] text-[#5A5F55]">
                          {preset.description}
                        </p>
                        <p className="mt-2 font-mono text-[11px] uppercase tracking-wider text-[#5A5F55]">
                          {preset.participant_names.join(" · ")}
                        </p>
                      </div>
                    </div>

                    <button
                      type="button"
                      disabled={busyPresetId !== null}
                      onClick={() => onLaunchPreset(preset.preset_id)}
                      className={`inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap px-4 py-2.5 text-sm font-semibold transition-opacity ${
                        siblingBusy
                          ? "cursor-not-allowed bg-[#292D27]/20 text-[#292D27]/55"
                          : "cursor-pointer bg-[#C1A33A] text-[#292D27] hover:opacity-90"
                      }`}
                    >
                      {isBusy ? "Opening…" : "Launch"}
                      <ArrowRight className="h-4 w-4" />
                    </button>
                  </li>
                );
              })}
            </ol>
          )}
        </section>
      </main>
    </div>
  );
}
