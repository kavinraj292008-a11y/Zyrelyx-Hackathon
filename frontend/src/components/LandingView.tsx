import { useState, type FormEvent } from "react";
import {
  ArrowRight,
  Lock,
  Play,
  Plus,
  ShieldCheck,
  Sparkles,
  WifiOff,
  Zap,
} from "lucide-react";
import type { DemoPresetSummary, HealthResponse } from "../types";

interface LandingViewProps {
  health: HealthResponse | null;
  wakingUp: boolean;
  backendError: string | null;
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
  backendError,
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

  return (
    <div className="min-h-screen bg-cream text-ink">
      <header className="border-b border-sand bg-ivory">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-ink text-ivory">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <h1 className="font-serif text-xl font-semibold tracking-tight text-ink">
                VaultPlan
              </h1>
              <p className="text-sm text-ink/70">
                Private budgets stay sealed. Only fair compromises hit the board.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {health ? (
              <span className="inline-flex items-center gap-2 rounded-full border border-sage/30 bg-sage-soft px-3.5 py-1.5 text-xs font-medium text-sage">
                <span className="h-2 w-2 rounded-full bg-sage" />
                {health.llm_configured
                  ? `Live Gemini Ready · ${health.venue_provider.replace("_", " ")}`
                  : `Simulated Mode · ${health.venue_provider.replace("_", " ")}`}
              </span>
            ) : wakingUp ? (
              <span className="inline-flex items-center gap-2 rounded-full border border-sand bg-cream px-3.5 py-1.5 text-xs font-medium text-ink/80">
                <span className="h-2 w-2 animate-pulse rounded-full bg-clay" />
                Waking up backend server (free tier may take ~30s)...
              </span>
            ) : (
              <span className="inline-flex items-center gap-2 rounded-full border border-clay/40 bg-clay-soft px-3.5 py-1.5 text-xs font-medium text-clay-dark">
                <WifiOff className="h-3.5 w-3.5" />
                Backend offline
              </span>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-10">
        {(backendError || actionError) && (
          <div
            role="alert"
            className="mb-8 rounded-lg border border-clay/60 bg-clay-soft px-4 py-3 text-sm font-medium text-clay-dark"
          >
            {actionError ?? backendError}
          </div>
        )}

        <section aria-labelledby="demo-heading" className="mb-10">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="mb-1 flex items-center gap-1.5 font-mono text-xs font-medium uppercase tracking-wider text-sage">
                <Lock className="h-3.5 w-3.5" />
                1-Click Demo Mode
              </p>
              <h2
                id="demo-heading"
                className="font-serif text-3xl font-semibold tracking-tight text-ink"
              >
                Watch private agents negotiate live
              </h2>
            </div>

            <div
              role="group"
              aria-label="Execution mode"
              className="inline-flex rounded-lg border border-sand bg-ivory p-1"
            >
              <button
                type="button"
                onClick={() => onToggleMock(false)}
                className={`inline-flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-sm font-medium transition-colors ${
                  !useMock
                    ? "bg-ink text-ivory"
                    : "text-ink/70 hover:text-ink"
                }`}
              >
                <Sparkles className="h-3.5 w-3.5" />
                Live Gemini Agents
              </button>
              <button
                type="button"
                onClick={() => onToggleMock(true)}
                className={`inline-flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-sm font-medium transition-colors ${
                  useMock
                    ? "bg-ink text-ivory"
                    : "text-ink/70 hover:text-ink"
                }`}
              >
                <Zap className="h-3.5 w-3.5" />
                Fast Simulated Demo
              </button>
            </div>
          </div>

          {presetsLoading ? (
            <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
              {[0, 1, 2].map((idx) => (
                <div
                  key={idx}
                  className="h-60 animate-pulse rounded-xl border border-sand bg-ivory p-6"
                />
              ))}
            </div>
          ) : presets.length === 0 ? (
            <div className="rounded-xl border border-sand bg-ivory p-8 text-center text-sm text-ink/70">
              No demo presets available. Start the FastAPI backend on port 8000 and refresh.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
              {presets.map((preset) => {
                const isBusy = busyPresetId === preset.preset_id;
                return (
                  <article
                    key={preset.preset_id}
                    className="flex flex-col justify-between rounded-xl border border-sand bg-ivory p-6 transition-colors hover:border-ink/35"
                  >
                    <div>
                      <h3 className="font-serif text-xl font-semibold text-ink">
                        {preset.title}
                      </h3>
                      <p className="mt-2 text-[15px] text-ink/75">
                        {preset.description}
                      </p>

                      <div className="mt-5 flex flex-wrap gap-2">
                        {preset.participant_names.map((name) => (
                          <span
                            key={name}
                            className="inline-flex items-center gap-1 rounded-full border border-sand bg-cream px-2.5 py-1 font-mono text-xs font-medium text-ink"
                          >
                            <Lock className="h-3 w-3 text-ink/60" />
                            {name}
                          </span>
                        ))}
                      </div>
                    </div>

                    <button
                      type="button"
                      disabled={busyPresetId !== null}
                      onClick={() => onLaunchPreset(preset.preset_id)}
                      className="mt-6 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-clay px-4 py-2.5 text-sm font-semibold text-ink transition-colors hover:bg-[#dc7c5f] disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      <Play className="h-4 w-4 fill-current" />
                      {isBusy
                        ? "Launching Room…"
                        : useMock
                        ? "Run Simulated Demo"
                        : "Run Live Demo"}
                    </button>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        <section
          aria-labelledby="custom-room-heading"
          className="rounded-xl border border-sand bg-ivory p-6"
        >
          <div className="mb-4">
            <h2
              id="custom-room-heading"
              className="font-serif text-xl font-semibold text-ink"
            >
              Custom Room
            </h2>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_auto_auto] lg:items-end">
            <form onSubmit={handleCreateSubmit} className="flex flex-col gap-2 sm:flex-row sm:items-end">
              <div className="flex-1">
                <label
                  htmlFor="room-topic"
                  className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink/65"
                >
                  Create a New Room
                </label>
                <input
                  id="room-topic"
                  type="text"
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder="e.g., Saturday dinner in Chennai"
                  className="w-full rounded-lg border border-sand bg-cream px-3.5 py-2.5 text-[15px] text-ink placeholder:text-ink/40"
                  required
                />
              </div>
              <button
                type="submit"
                disabled={creating || !topic.trim()}
                className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-ink px-5 py-2.5 text-sm font-semibold text-ivory transition-colors hover:bg-ink/90 disabled:cursor-not-allowed disabled:opacity-60"
              >
                <Plus className="h-4 w-4" />
                {creating ? "Creating…" : "Create Room"}
              </button>
            </form>

            <div className="hidden h-10 w-px bg-sand lg:block" aria-hidden="true" />

            <form onSubmit={handleJoinSubmit} className="flex flex-col gap-2 sm:flex-row sm:items-end">
              <div>
                <label
                  htmlFor="room-code"
                  className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-ink/65"
                >
                  Join by Code
                </label>
                <input
                  id="room-code"
                  type="text"
                  maxLength={10}
                  value={joinCode}
                  onChange={(e) => setJoinCode(e.target.value.toUpperCase())}
                  placeholder="PLAN42"
                  className="w-full rounded-lg border border-sand bg-cream px-3.5 py-2.5 font-mono text-[15px] uppercase tracking-widest text-ink placeholder:text-ink/40 sm:w-40"
                  required
                />
              </div>
              <button
                type="submit"
                disabled={joining || !joinCode.trim()}
                className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg border border-ink bg-transparent px-4 py-2.5 text-sm font-semibold text-ink transition-colors hover:bg-ink hover:text-ivory disabled:cursor-not-allowed disabled:opacity-60"
              >
                {joining ? "Joining…" : "Join"}
                <ArrowRight className="h-4 w-4" />
              </button>
            </form>
          </div>
        </section>
      </main>
    </div>
  );
}
