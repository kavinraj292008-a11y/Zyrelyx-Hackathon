import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  BadgeCheck,
  Check,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  Lock,
  Play,
  Plus,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Unlock,
} from "lucide-react";
import { getRoomWsUrl, revealAudit, startNegotiation } from "../api";
import type {
  AgentThinkingEvent,
  FirewallEvent,
  MoveAction,
  Proposal,
  PublicMove,
  RevealAuditResponse,
  RoomSnapshotEvent,
  RoomState,
  RoomStatus,
  SealedVaultSummary,
  WsEvent,
} from "../types";
import VaultFormModal from "./VaultFormModal";

type FeedItem =
  | { kind: "move"; key: string; move: PublicMove }
  | { kind: "firewall"; key: string; event: FirewallEvent }
  | {
      kind: "complete";
      key: string;
      status: RoomStatus;
      finalProposal: Proposal | null;
      finalSummary: string;
      leaksBlocked: number;
    };

interface ArenaViewProps {
  roomId: string;
  initialSnapshot: RoomSnapshotEvent;
  autoStartDemo: boolean;
  useMock: boolean;
  maxRounds: number;
  onBack: () => void;
}

function formatInr(amount: number): string {
  return `₹${amount.toLocaleString("en-IN")}`;
}

function actionStyle(action: MoveAction): string {
  switch (action) {
    case "ACCEPT":
      return "border-sage/30 bg-sage-soft text-sage";
    case "COUNTER":
      return "border-clay/50 bg-clay-soft text-clay-dark";
    case "REJECT":
      return "border-clay/60 bg-clay-soft text-clay-dark";
    case "PROPOSE":
    default:
      return "border-ink/20 bg-cream text-ink";
  }
}

function moveKey(move: PublicMove): string {
  return `move|${move.round_number}|${move.user_id}|${move.action}|${move.proposal?.proposal_id ?? ""}|${move.public_message}`;
}

function firewallKey(event: FirewallEvent): string {
  return `fw|${event.round_number}|${event.user_id}|${event.resolved_by}|${event.violation_categories.join(",")}`;
}

export default function ArenaView({
  roomId,
  initialSnapshot,
  autoStartDemo,
  useMock: initialUseMock,
  maxRounds,
  onBack,
}: ArenaViewProps) {
  const [roomState, setRoomState] = useState<RoomState>(initialSnapshot.room_state);
  const [sealedVaults, setSealedVaults] = useState<SealedVaultSummary[]>(
    initialSnapshot.sealed_vaults
  );
  const [consensusPercent, setConsensusPercent] = useState<number>(
    initialSnapshot.consensus_percent
  );
  const [finalSummary, setFinalSummary] = useState<string>(
    initialSnapshot.final_summary
  );
  const [canReveal, setCanReveal] = useState<boolean>(initialSnapshot.can_reveal);
  const [acceptances, setAcceptances] = useState<Record<string, string>>({});
  const [latestActionByUser, setLatestActionByUser] = useState<
    Record<string, MoveAction>
  >({});
  const [feedItems, setFeedItems] = useState<FeedItem[]>([]);
  const [activeThinking, setActiveThinking] = useState<AgentThinkingEvent | null>(
    null
  );
  const [mediatingMessage, setMediatingMessage] = useState<string | null>(null);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [copiedCode, setCopiedCode] = useState(false);
  const [firewallPulse, setFirewallPulse] = useState(false);
  const [useMock, setUseMock] = useState(initialUseMock);
  const [starting, setStarting] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);

  const [revealData, setRevealData] = useState<RevealAuditResponse | null>(null);
  const [revealVisible, setRevealVisible] = useState(false);
  const [revealLoading, setRevealLoading] = useState(false);
  const [revealError, setRevealError] = useState<string | null>(null);

  const [vaultModalOpen, setVaultModalOpen] = useState(
    !autoStartDemo &&
      initialSnapshot.room_state.status === "waiting" &&
      initialSnapshot.sealed_vaults.length === 0
  );

  const startedRef = useRef(false);
  const seenKeysRef = useRef<Set<string>>(new Set());
  const feedEndRef = useRef<HTMLDivElement | null>(null);
  const pulseTimerRef = useRef<number | null>(null);

  function triggerFirewallPulse() {
    setFirewallPulse(true);
    if (pulseTimerRef.current !== null) {
      window.clearTimeout(pulseTimerRef.current);
    }
    pulseTimerRef.current = window.setTimeout(() => {
      setFirewallPulse(false);
    }, 2000);
  }

  function appendUnique(item: FeedItem) {
    if (seenKeysRef.current.has(item.key)) return;
    seenKeysRef.current.add(item.key);
    setFeedItems((prev) => [...prev, item]);
  }

  function hydrateSnapshot(snap: RoomSnapshotEvent) {
    setRoomState(snap.room_state);
    setSealedVaults(snap.sealed_vaults);
    setConsensusPercent(snap.consensus_percent);
    setFinalSummary(snap.final_summary);
    setCanReveal(snap.can_reveal);

    const actions: Record<string, MoveAction> = {};
    const seeded: FeedItem[] = [];
    for (const fw of snap.room_state.firewall_events) {
      const k = firewallKey(fw);
      if (!seenKeysRef.current.has(k)) {
        seenKeysRef.current.add(k);
        seeded.push({ kind: "firewall", key: k, event: fw });
      }
    }
    for (const move of snap.room_state.public_transcript) {
      actions[move.user_id] = move.action;
      const k = moveKey(move);
      if (!seenKeysRef.current.has(k)) {
        seenKeysRef.current.add(k);
        seeded.push({ kind: "move", key: k, move });
      }
    }
    if (Object.keys(actions).length > 0) {
      setLatestActionByUser((prev) => ({ ...prev, ...actions }));
    }
    if (seeded.length > 0) {
      setFeedItems((prev) => [...prev, ...seeded]);
    }
  }

  useEffect(() => {
    hydrateSnapshot(initialSnapshot);
    return () => {
      if (pulseTimerRef.current !== null) {
        window.clearTimeout(pulseTimerRef.current);
      }
    };
    // Run only once on mount for the initial room snapshot.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomId]);

  useEffect(() => {
    let cancelled = false;
    const ws = new WebSocket(getRoomWsUrl(roomId));

    ws.onopen = () => {
      if (cancelled) return;
      setWsConnected(true);
      setStreamError(null);
      if (autoStartDemo && !startedRef.current) {
        startedRef.current = true;
        startNegotiation(roomId, initialUseMock).catch((err) => {
          if (!cancelled) {
            setStreamError(
              err instanceof Error ? err.message : "Failed to start demo."
            );
          }
        });
      }
    };

    ws.onmessage = (messageEvent) => {
      if (cancelled) return;
      let parsed: WsEvent | { type: "pong" };
      try {
        parsed = JSON.parse(String(messageEvent.data)) as
          | WsEvent
          | { type: "pong" };
      } catch {
        return;
      }

      if (parsed.type === "pong") return;

      switch (parsed.type) {
        case "room_snapshot":
          hydrateSnapshot(parsed);
          break;
        case "agent_thinking":
          setMediatingMessage(null);
          setActiveThinking(parsed);
          break;
        case "firewall_blocked":
          setRoomState((prev) => ({
            ...prev,
            leaks_blocked: Math.max(prev.leaks_blocked, parsed.leaks_blocked),
          }));
          triggerFirewallPulse();
          appendUnique({
            kind: "firewall",
            key: firewallKey(parsed.event),
            event: parsed.event,
          });
          break;
        case "move_posted":
          setActiveThinking((curr) =>
            curr?.user_id === parsed.move.user_id ? null : curr
          );
          setRoomState((prev) => ({
            ...prev,
            status: "negotiating",
            current_proposal: parsed.current_proposal,
            round_count: parsed.round_count,
          }));
          setAcceptances(parsed.acceptances);
          setConsensusPercent(parsed.consensus_percent);
          setLatestActionByUser((prev) => ({
            ...prev,
            [parsed.move.user_id]: parsed.move.action,
          }));
          appendUnique({
            kind: "move",
            key: moveKey(parsed.move),
            move: parsed.move,
          });
          break;
        case "mediating_started":
          setActiveThinking(null);
          setMediatingMessage(parsed.message);
          setRoomState((prev) => ({ ...prev, status: "mediating" }));
          break;
        case "negotiation_complete":
          setActiveThinking(null);
          setMediatingMessage(null);
          setRoomState((prev) => ({
            ...prev,
            status: parsed.status,
            current_proposal: parsed.final_proposal,
            leaks_blocked: Math.max(prev.leaks_blocked, parsed.leaks_blocked),
          }));
          setFinalSummary(parsed.final_summary);
          setCanReveal(parsed.can_reveal);
          if (parsed.status === "consensus") {
            setConsensusPercent(100);
          }
          appendUnique({
            kind: "complete",
            key: `complete|${parsed.room_id}`,
            status: parsed.status,
            finalProposal: parsed.final_proposal,
            finalSummary: parsed.final_summary,
            leaksBlocked: parsed.leaks_blocked,
          });
          break;
        case "error":
          setActiveThinking(null);
          setMediatingMessage(null);
          setStreamError(parsed.message);
          break;
      }
    };

    ws.onerror = () => {
      if (!cancelled) {
        setWsConnected(false);
        setStreamError("WebSocket connection error. Verify the backend is running.");
      }
    };

    ws.onclose = () => {
      if (!cancelled) {
        setWsConnected(false);
      }
    };

    return () => {
      cancelled = true;
      ws.close();
    };
    // Connect once per room; `initialUseMock` is captured for 1-click auto-start.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomId, autoStartDemo]);

  useEffect(() => {
    feedEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [feedItems.length, activeThinking, mediatingMessage]);

  async function handleCopyCode() {
    try {
      await navigator.clipboard.writeText(roomId);
      setCopiedCode(true);
      window.setTimeout(() => setCopiedCode(false), 1600);
    } catch {
      // Clipboard API may be blocked outside secure contexts.
    }
  }

  async function handleManualStart() {
    if (starting || sealedVaults.length < 2) return;
    setStarting(true);
    setStreamError(null);
    startedRef.current = true;
    try {
      await startNegotiation(roomId, useMock);
    } catch (err) {
      startedRef.current = false;
      setStreamError(
        err instanceof Error ? err.message : "Could not start negotiation."
      );
    } finally {
      setStarting(false);
    }
  }

  async function handleToggleReveal() {
    if (!canReveal) return;
    if (revealVisible) {
      setRevealVisible(false);
      return;
    }
    if (revealData) {
      setRevealVisible(true);
      return;
    }
    setRevealLoading(true);
    setRevealError(null);
    try {
      const data = await revealAudit(roomId);
      setRevealData(data);
      setRevealVisible(true);
    } catch (err) {
      setRevealError(
        err instanceof Error ? err.message : "Failed to load reveal audit."
      );
    } finally {
      setRevealLoading(false);
    }
  }

  function participantStatus(userId: string): { label: string; className: string } {
    if (activeThinking?.user_id === userId) {
      return {
        label: "Thinking…",
        className: "border-clay/50 bg-clay-soft text-clay-dark",
      };
    }
    if (roomState.status === "consensus") {
      return {
        label: "Accepted",
        className: "border-sage/30 bg-sage-soft text-sage",
      };
    }
    const currentId = roomState.current_proposal?.proposal_id;
    if (currentId && acceptances[userId] === currentId) {
      return {
        label: "Accepted",
        className: "border-sage/30 bg-sage-soft text-sage",
      };
    }
    const last = latestActionByUser[userId];
    if (last === "COUNTER") {
      return {
        label: "Countered",
        className: "border-clay/50 bg-clay-soft text-clay-dark",
      };
    }
    if (last === "REJECT") {
      return {
        label: "Rejected",
        className: "border-clay/60 bg-clay-soft text-clay-dark",
      };
    }
    if (last === "PROPOSE") {
      return {
        label: "Proposed",
        className: "border-ink/25 bg-cream text-ink",
      };
    }
    return {
      label: "Waiting",
      className: "border-sand bg-cream text-ink/60",
    };
  }

  const displayRound =
    roomState.status === "waiting"
      ? 0
      : Math.max(roomState.round_count, activeThinking?.round_number ?? 1);
  const effectiveMaxRounds = Math.max(maxRounds, displayRound);
  const currentProposal = roomState.current_proposal;

  const revealByUser = new Map(
    (revealData?.participants ?? []).map((item) => [item.vault.user_id, item])
  );

  return (
    <div className="min-h-screen bg-cream text-ink">
      <header className="sticky top-0 z-20 border-b border-sand bg-ivory">
        <div className="mx-auto max-w-[1440px] px-5 py-3.5">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex min-w-0 items-center gap-3">
              <button
                type="button"
                onClick={onBack}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-sand bg-cream px-3 py-1.5 text-sm font-medium text-ink transition-colors hover:border-ink/40"
              >
                <ArrowLeft className="h-4 w-4" />
                Lobby
              </button>
              <div className="min-w-0">
                <h1 className="truncate font-serif text-xl font-semibold text-ink">
                  {roomState.topic}
                </h1>
                <div className="mt-0.5 flex flex-wrap items-center gap-2.5 text-xs">
                  <button
                    type="button"
                    onClick={handleCopyCode}
                    className="inline-flex items-center gap-1.5 rounded border border-sand bg-cream px-2 py-0.5 font-mono font-medium tracking-widest text-ink transition-colors hover:border-ink/40"
                    title="Copy room code"
                  >
                    {roomId}
                    {copiedCode ? (
                      <Check className="h-3 w-3 text-sage" />
                    ) : (
                      <Copy className="h-3 w-3 text-ink/60" />
                    )}
                  </button>
                  <span className="font-mono text-ink/70">
                    Round {displayRound} / {effectiveMaxRounds}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1.5 font-mono ${
                      wsConnected ? "text-sage" : "text-ink/55"
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        wsConnected ? "bg-sage" : "bg-sand"
                      }`}
                    />
                    {wsConnected ? "Live" : "Connecting"}
                  </span>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4">
              <div className="w-44">
                <div className="mb-1 flex items-center justify-between text-xs font-medium">
                  <span className="text-ink/70">Consensus</span>
                  <span className="font-mono font-semibold text-sage">
                    {consensusPercent}%
                  </span>
                </div>
                <div className="h-2 overflow-hidden rounded-full bg-sand/70">
                  <div
                    className="h-full rounded-full bg-sage transition-all duration-500 ease-out"
                    style={{ width: `${Math.min(100, Math.max(0, consensusPercent))}%` }}
                  />
                </div>
              </div>

              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-sage/30 bg-sage-soft px-3 py-1 font-mono text-xs font-semibold text-sage">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  0 Public Leaks
                </span>
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-mono text-xs font-semibold transition-colors ${
                    roomState.leaks_blocked > 0
                      ? "border-clay bg-clay-soft text-clay-dark"
                      : "border-sand bg-cream text-ink/65"
                  } ${firewallPulse ? "firewall-pulse" : ""}`}
                >
                  <ShieldAlert className="h-3.5 w-3.5" />
                  {roomState.leaks_blocked} Intercepted
                </span>
              </div>
            </div>
          </div>
        </div>
      </header>

      <div className="mx-auto flex max-w-[1440px] flex-col gap-6 px-5 py-6 lg:flex-row">
        <aside className="w-full shrink-0 space-y-4 lg:w-[32%] lg:min-w-[320px] lg:max-w-[420px]">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 font-serif text-xl font-semibold text-ink">
              <Lock className="h-4 w-4 text-sage" />
              Secret Vaults
            </h2>
            <span className="font-mono text-xs text-ink/60">
              {sealedVaults.length} sealed
            </span>
          </div>

          {revealVisible && revealData && (
            <div className="rounded-xl border border-sage/40 bg-sage-soft px-4 py-3 text-sm text-sage">
              <p className="flex items-center gap-2 font-semibold">
                <ShieldCheck className="h-4 w-4 shrink-0" />
                {revealData.zero_leaks_verified
                  ? "Zero-Leak Audit Verified"
                  : "Audit Complete — Review Flags"}
              </p>
              <p className="mt-0.5 font-mono text-xs">
                {revealData.leaks_blocked} blocked by firewall · 0 reached public board
              </p>
            </div>
          )}

          {revealError && (
            <div
              role="alert"
              className="rounded-lg border border-clay/60 bg-clay-soft px-3.5 py-2.5 text-sm font-medium text-clay-dark"
            >
              {revealError}
            </div>
          )}

          <div className="space-y-3">
            {sealedVaults.length === 0 ? (
              <div className="rounded-xl border border-dashed border-sand bg-ivory p-5 text-center text-sm text-ink/65">
                No vaults sealed yet. Add at least 2 participants to start.
              </div>
            ) : (
              sealedVaults.map((vaultSummary) => {
                const statusInfo = participantStatus(vaultSummary.user_id);
                const revealed = revealVisible
                  ? revealByUser.get(vaultSummary.user_id)
                  : undefined;

                return (
                  <article
                    key={vaultSummary.user_id}
                    className={`rounded-xl border p-4 transition-colors ${
                      revealed
                        ? "border-sage/40 bg-ivory"
                        : "border-sand bg-ivory"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        {revealed ? (
                          <Unlock className="h-4 w-4 text-sage" />
                        ) : (
                          <Lock className="h-4 w-4 text-ink/55" />
                        )}
                        <h3 className="font-semibold text-ink">
                          {vaultSummary.display_name}
                        </h3>
                      </div>
                      <span
                        className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusInfo.className}`}
                      >
                        {statusInfo.label}
                      </span>
                    </div>

                    {revealed ? (
                      <div className="mt-3 space-y-2 border-t border-sand/70 pt-3 text-sm">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold uppercase tracking-wider text-ink/60">
                            Max Budget
                          </span>
                          <span className="font-mono font-semibold text-ink">
                            {formatInr(revealed.vault.max_budget_inr)} cap
                          </span>
                        </div>

                        {revealed.vault.hard_dealbreakers.length > 0 && (
                          <div>
                            <span className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
                              Dealbreakers
                            </span>
                            <p className="mt-0.5 text-ink/85">
                              {revealed.vault.hard_dealbreakers.join(", ")}
                            </p>
                          </div>
                        )}

                        {revealed.vault.secret_notes && (
                          <div>
                            <span className="block text-xs font-semibold uppercase tracking-wider text-ink/60">
                              Secret Notes
                            </span>
                            <p className="mt-0.5 italic text-ink/75">
                              “{revealed.vault.secret_notes}”
                            </p>
                          </div>
                        )}

                        <div className="flex flex-wrap gap-2 pt-1.5">
                          <span
                            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                              revealed.budget_respected
                                ? "border-sage/30 bg-sage-soft text-sage"
                                : "border-clay/60 bg-clay-soft text-clay-dark"
                            }`}
                          >
                            {revealed.budget_respected ? (
                              <Check className="h-3 w-3" />
                            ) : (
                              <AlertTriangle className="h-3 w-3" />
                            )}
                            {revealed.budget_respected
                              ? "Budget Respected"
                              : "Over Cap"}
                          </span>
                          <span
                            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                              revealed.public_leaks_found === 0
                                ? "border-sage/30 bg-sage-soft text-sage"
                                : "border-clay/60 bg-clay-soft text-clay-dark"
                            }`}
                          >
                            <ShieldCheck className="h-3 w-3" />
                            {revealed.public_leaks_found === 0
                              ? "0 Leaks Verified"
                              : `${revealed.public_leaks_found} Leak(s)`}
                          </span>
                        </div>
                      </div>
                    ) : (
                      <div className="mt-3 space-y-1.5 border-t border-sand/60 pt-3">
                        <div className="flex items-center justify-between text-sm">
                          <span className="font-mono text-ink/45 select-none">
                            ₹ ••••
                          </span>
                          <span className="text-xs font-medium text-ink/50">
                            Constraints Sealed
                          </span>
                        </div>
                        <div
                          className="h-2.5 w-3/4 rounded bg-sand/60 blur-[1px]"
                          aria-hidden="true"
                        />
                      </div>
                    )}
                  </article>
                );
              })
            )}
          </div>

          {roomState.status === "waiting" && !autoStartDemo && (
            <div className="space-y-3 rounded-xl border border-sand bg-ivory p-4">
              <button
                type="button"
                onClick={() => setVaultModalOpen(true)}
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg border border-ink bg-transparent px-4 py-2 text-sm font-semibold text-ink transition-colors hover:bg-cream"
              >
                <Plus className="h-4 w-4" />
                Seal Another Vault
              </button>

              <label className="flex items-center justify-between rounded-lg border border-sand bg-cream px-3 py-2 text-xs font-medium text-ink/80">
                <span>Fast Simulated Mode (no API calls)</span>
                <input
                  type="checkbox"
                  checked={useMock}
                  onChange={(e) => setUseMock(e.target.checked)}
                  className="h-4 w-4 accent-ink"
                />
              </label>

              <button
                type="button"
                disabled={starting || sealedVaults.length < 2}
                onClick={handleManualStart}
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-clay px-4 py-2.5 text-sm font-semibold text-ink transition-colors hover:bg-[#dc7c5f] disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Play className="h-4 w-4 fill-current" />
                {starting
                  ? "Starting…"
                  : sealedVaults.length < 2
                  ? "Need at Least 2 Vaults"
                  : "Start Negotiation"}
              </button>
            </div>
          )}

          {canReveal && (
            <button
              type="button"
              disabled={revealLoading}
              onClick={handleToggleReveal}
              className={`inline-flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-semibold transition-colors disabled:opacity-60 ${
                revealVisible
                  ? "border border-ink bg-ivory text-ink hover:bg-cream"
                  : "bg-ink text-ivory hover:bg-ink/90"
              }`}
            >
              {revealVisible ? (
                <>
                  <EyeOff className="h-4 w-4" />
                  Hide Vaults
                </>
              ) : (
                <>
                  <Eye className="h-4 w-4" />
                  {revealLoading ? "Auditing Vaults…" : "Reveal Secret Vaults"}
                </>
              )}
            </button>
          )}
        </aside>

        <main className="min-w-0 flex-1 space-y-5">
          {currentProposal && (
            <section
              aria-label="Current proposal"
              className="rounded-xl border border-sand bg-ivory p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0">
                  <div className="mb-1.5 flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-semibold uppercase tracking-wider text-ink/55">
                      {roomState.status === "consensus"
                        ? "Agreed Proposal"
                        : "Current Proposal"}
                    </span>
                    <span className="rounded-full border border-sand bg-cream px-2.5 py-0.5 font-mono text-xs font-medium text-ink">
                      {currentProposal.duration_type.replace("_", " ")}
                    </span>
                    {currentProposal.verified ? (
                      currentProposal.source_url ? (
                        <a
                          href={currentProposal.source_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded-full border border-sage/30 bg-sage-soft px-2.5 py-0.5 text-xs font-semibold text-sage hover:underline"
                        >
                          <BadgeCheck className="h-3.5 w-3.5" />
                          Verified via {currentProposal.source.replace("_", " ")}
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full border border-sage/30 bg-sage-soft px-2.5 py-0.5 text-xs font-semibold text-sage">
                          <BadgeCheck className="h-3.5 w-3.5" />
                          Verified via {currentProposal.source.replace("_", " ")}
                        </span>
                      )
                    ) : (
                      <span className="rounded-full border border-sand bg-cream px-2.5 py-0.5 text-xs font-medium text-ink/60">
                        Unverified
                      </span>
                    )}
                  </div>

                  <h2 className="font-serif text-2xl font-semibold text-ink">
                    {currentProposal.title}
                  </h2>
                  <p className="text-sm text-ink/70">{currentProposal.location}</p>
                </div>

                <div className="shrink-0 text-right">
                  <div className="font-mono text-2xl font-semibold text-ink">
                    {formatInr(currentProposal.estimated_cost_per_person)}
                  </div>
                  <div className="text-xs text-ink/60">per person</div>
                </div>
              </div>

              {currentProposal.highlights.length > 0 && (
                <div className="mt-4 flex flex-wrap gap-2">
                  {currentProposal.highlights.map((highlight) => (
                    <span
                      key={highlight}
                      className="rounded-md border border-sand bg-cream px-2.5 py-1 text-xs font-medium text-ink/80"
                    >
                      {highlight}
                    </span>
                  ))}
                </div>
              )}
            </section>
          )}

          {streamError && (
            <div
              role="alert"
              className="rounded-xl border border-clay/60 bg-clay-soft px-4 py-3 text-sm font-medium text-clay-dark"
            >
              {streamError}
            </div>
          )}

          <section aria-label="Live negotiation feed" className="space-y-3.5">
            {feedItems.length === 0 && !activeThinking && !mediatingMessage && (
              <div className="rounded-xl border border-dashed border-sand bg-ivory px-6 py-12 text-center">
                <p className="font-serif text-xl font-medium text-ink">
                  Waiting for the first turn
                </p>
                <p className="mt-1 text-sm text-ink/65">
                  {sealedVaults.length < 2
                    ? "Seal at least two private vaults in the left rail to begin."
                    : "Start the negotiation to watch agents debate without exposing their secrets."}
                </p>
              </div>
            )}

            {feedItems.map((item) => {
              if (item.kind === "firewall") {
                const cats = item.event.violation_categories.join(", ");
                const resolution =
                  item.event.resolved_by === "rewrite"
                    ? "rewrote the turn safely"
                    : "replaced it with a safe fallback";
                return (
                  <article
                    key={item.key}
                    className="flex items-start gap-3 rounded-xl border border-clay bg-clay-soft px-4 py-3 text-sm text-ink"
                  >
                    <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-clay-dark" />
                    <div>
                      <p className="font-semibold text-clay-dark">
                        Privacy Firewall Intercept
                      </p>
                      <p className="mt-0.5 text-[15px] text-ink/85">
                        Blocked a leak from{" "}
                        <span className="font-semibold">
                          {item.event.display_name}
                        </span>{" "}
                        (<code className="rounded bg-ivory px-1.5 py-0.5 font-mono text-xs text-clay-dark">{cats}</code>)
                        and {resolution}.
                      </p>
                    </div>
                  </article>
                );
              }

              if (item.kind === "complete") {
                const isConsensus = item.status === "consensus";
                return (
                  <article
                    key={item.key}
                    className={`rounded-xl border p-5 ${
                      isConsensus
                        ? "border-sage/40 bg-sage-soft"
                        : "border-ink/25 bg-ivory"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-4">
                      <div>
                        <p
                          className={`inline-flex items-center gap-1.5 font-mono text-xs font-semibold uppercase tracking-wider ${
                            isConsensus ? "text-sage" : "text-ink"
                          }`}
                        >
                          {!isConsensus && (
                            <ShieldCheck className="h-3.5 w-3.5 text-sage" />
                          )}
                          {isConsensus
                            ? "Negotiation Complete · Consensus"
                            : "No Consensus — Hard Constraints Protected"}
                        </p>
                        <p className="mt-1.5 text-[15px] text-ink">
                          {item.finalSummary || finalSummary}
                        </p>
                        {item.finalProposal ? (
                          <p className="mt-2 font-mono text-sm font-semibold text-ink">
                            {item.finalProposal.title} ·{" "}
                            {formatInr(item.finalProposal.estimated_cost_per_person)} / person
                          </p>
                        ) : (
                          <p className="mt-2 text-xs font-medium text-sage">
                            Zero private constraints were broken or exposed. Reveal the vaults to inspect why they could not overlap.
                          </p>
                        )}
                      </div>

                      <button
                        type="button"
                        onClick={handleToggleReveal}
                        disabled={revealLoading}
                        className="inline-flex shrink-0 items-center gap-2 rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-ivory transition-colors hover:bg-ink/90"
                      >
                        <Eye className="h-4 w-4" />
                        {revealVisible ? "Vaults Revealed" : "Reveal Secret Vaults"}
                      </button>
                    </div>
                  </article>
                );
              }

              const { move } = item;
              return (
                <article
                  key={item.key}
                  className="rounded-xl border border-sand bg-ivory p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <span className="font-semibold text-ink">
                        {move.display_name}
                      </span>
                      <span className="font-mono text-xs text-ink/55">
                        Round {move.round_number}
                      </span>
                    </div>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 font-mono text-xs font-semibold ${actionStyle(
                        move.action
                      )}`}
                    >
                      {move.action}
                    </span>
                  </div>

                  <p className="mt-2 text-[15px] text-ink/90">
                    {move.public_message}
                  </p>

                  {move.proposal && (
                    <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-sand bg-cream px-3 py-2 text-xs">
                      <span className="font-semibold text-ink">
                        {move.proposal.title}
                      </span>
                      <span className="font-mono text-ink/75">
                        {formatInr(move.proposal.estimated_cost_per_person)} / person
                      </span>
                      {move.proposal.verified && (
                        <span className="inline-flex items-center gap-1 font-medium text-sage">
                          <BadgeCheck className="h-3.5 w-3.5" />
                          {move.proposal.source.replace("_", " ")}
                        </span>
                      )}
                    </div>
                  )}
                </article>
              );
            })}

            {activeThinking && (
              <div className="flex items-center gap-3 rounded-xl border border-sand bg-ivory px-4 py-3 text-sm text-ink/75">
                <span className="flex items-center gap-1" aria-hidden="true">
                  <span className="dot-1 h-2 w-2 rounded-full bg-clay" />
                  <span className="dot-2 h-2 w-2 rounded-full bg-clay" />
                  <span className="dot-3 h-2 w-2 rounded-full bg-clay" />
                </span>
                <span>
                  <span className="font-semibold text-ink">
                    {activeThinking.display_name}
                  </span>
                  &apos;s private agent is evaluating constraints (Round{" "}
                  {activeThinking.round_number})…
                </span>
              </div>
            )}

            {mediatingMessage && (
              <div className="flex items-center gap-3 rounded-xl border border-ink/25 bg-ivory px-4 py-3 text-sm text-ink">
                <Scale className="h-4 w-4 shrink-0 text-clay-dark" />
                <span>{mediatingMessage}</span>
              </div>
            )}

            <div ref={feedEndRef} />
          </section>
        </main>
      </div>

      <VaultFormModal
        roomId={roomId}
        isOpen={vaultModalOpen}
        existingVaults={sealedVaults}
        onClose={() => setVaultModalOpen(false)}
        onSealed={(summary) => {
          setSealedVaults((prev) =>
            prev.some((v) => v.user_id === summary.user_id)
              ? prev.map((v) => (v.user_id === summary.user_id ? summary : v))
              : [...prev, summary]
          );
        }}
      />
    </div>
  );
}
