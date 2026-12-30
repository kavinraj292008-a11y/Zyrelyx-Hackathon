import { useEffect, useRef, useState, type FormEvent } from "react";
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
  Plus,
  ShieldAlert,
  ShieldCheck,
  Unlock,
} from "lucide-react";
import {
  getRoomWsUrl,
  revealAudit,
  startNegotiation,
  submitVault,
} from "../api";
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
  SecretVault,
  WsEvent,
} from "../types";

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

function moveKey(move: PublicMove): string {
  return `move|${move.round_number}|${move.user_id}|${move.action}|${move.proposal?.proposal_id ?? ""}|${move.public_message}`;
}

function firewallKey(event: FirewallEvent): string {
  return `fw|${event.round_number}|${event.user_id}|${event.resolved_by}|${event.violation_categories.join(",")}`;
}

function buildUniqueUserId(
  displayName: string,
  existingVaults: SealedVaultSummary[]
): string {
  const base =
    displayName
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "member";
  const taken = new Set(existingVaults.map((v) => v.user_id));
  if (!taken.has(base)) return base;
  let counter = 2;
  while (taken.has(`${base}-${counter}`)) {
    counter += 1;
  }
  return `${base}-${counter}`;
}

function parseCsvList(raw: string): string[] {
  return raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function articleFor(word: string): string {
  return /^[aeiou]/i.test(word) ? "an" : "a";
}

function actionColor(action: MoveAction): string {
  switch (action) {
    case "ACCEPT":
      return "text-[#3A543B]";
    case "COUNTER":
      return "text-[#292D27]";
    case "REJECT":
      return "text-[#9E472A]";
    case "PROPOSE":
    default:
      return "text-[#5A5F55]";
  }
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

  const [revealData, setRevealData] = useState<RevealAuditResponse | null>(null);
  const [revealVisible, setRevealVisible] = useState(false);
  const [revealLoading, setRevealLoading] = useState(false);
  const [revealError, setRevealError] = useState<string | null>(null);

  const [vaultFormOpen, setVaultFormOpen] = useState(
    !autoStartDemo &&
      initialSnapshot.room_state.status === "waiting" &&
      initialSnapshot.sealed_vaults.length === 0
  );
  const [vName, setVName] = useState("");
  const [vBudget, setVBudget] = useState("");
  const [vDealbreakers, setVDealbreakers] = useState("");
  const [vPreferences, setVPreferences] = useState("");
  const [vNotes, setVNotes] = useState("");
  const [vSubmitting, setVSubmitting] = useState(false);
  const [vError, setVError] = useState<string | null>(null);
  const [vSealedFlash, setVSealedFlash] = useState<string | null>(null);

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
    // Hydrate once per room mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomId]);

  useEffect(() => {
    let cancelled = false;
    const ws = new WebSocket(getRoomWsUrl(roomId));

    ws.onopen = () => {
      if (cancelled) return;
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
        setStreamError(
          "Connection interrupted. Check that the API server is running."
        );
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
      window.setTimeout(() => setCopiedCode(false), 1500);
    } catch {
      // Clipboard may be restricted outside HTTPS/localhost.
    }
  }

  async function handleSealVault(event: FormEvent) {
    event.preventDefault();
    setVError(null);
    setVSealedFlash(null);

    const cleanedName = vName.trim();
    const parsedBudget = Number(vBudget);
    if (!cleanedName) {
      setVError("Display name is required.");
      return;
    }
    if (!Number.isFinite(parsedBudget) || parsedBudget < 0) {
      setVError("Enter a valid INR budget.");
      return;
    }

    const vault: SecretVault = {
      user_id: buildUniqueUserId(cleanedName, sealedVaults),
      display_name: cleanedName,
      max_budget_inr: Math.round(parsedBudget),
      hard_dealbreakers: parseCsvList(vDealbreakers),
      soft_preferences: parseCsvList(vPreferences),
      secret_notes: vNotes.trim(),
    };

    setVSubmitting(true);
    try {
      const res = await submitVault(roomId, vault);
      setVName("");
      setVBudget("");
      setVDealbreakers("");
      setVPreferences("");
      setVNotes("");
      setVSealedFlash(`${res.display_name} sealed.`);
      setSealedVaults((prev) =>
        prev.some((v) => v.user_id === res.user_id)
          ? prev
          : [
              ...prev,
              {
                user_id: res.user_id,
                display_name: res.display_name,
                vault_locked: true,
              },
            ]
      );
    } catch (err) {
      setVError(err instanceof Error ? err.message : "Could not seal vault.");
    } finally {
      setVSubmitting(false);
    }
  }

  async function handleManualStart() {
    if (starting || sealedVaults.length < 2) return;
    setStarting(true);
    setStreamError(null);
    startedRef.current = true;
    try {
      setVaultFormOpen(false);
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
        err instanceof Error ? err.message : "Failed to load audit."
      );
    } finally {
      setRevealLoading(false);
    }
  }

  function participantStatus(userId: string): string {
    if (activeThinking?.user_id === userId) return "Thinking…";
    if (roomState.status === "consensus") return "Accepted";
    const currentId = roomState.current_proposal?.proposal_id;
    if (currentId && acceptances[userId] === currentId) return "Accepted";
    const last = latestActionByUser[userId];
    if (last === "COUNTER") return "Countered";
    if (last === "REJECT") return "Rejected";
    if (last === "PROPOSE") return "Proposed";
    return "Sealed";
  }

  const displayRound =
    roomState.status === "waiting"
      ? 0
      : Math.max(roomState.round_count, activeThinking?.round_number ?? 1);
  const effectiveMaxRounds = Math.max(maxRounds, displayRound);
  const currentProposal = roomState.current_proposal;
  const startDisabled = starting || sealedVaults.length < 2;
  const revealByUser = new Map(
    (revealData?.participants ?? []).map((item) => [item.vault.user_id, item])
  );

  return (
    <div className="min-h-screen bg-[#E9E0C7] text-[#292D27]">
      <header
        className="rule-b sticky top-0 z-30 bg-[#E9E0C7]"
        style={{ backgroundColor: "#E9E0C7" }}
      >
        <div className="mx-auto flex min-h-[58px] max-w-[1440px] flex-wrap items-center justify-between gap-4 px-5 py-2.5 lg:px-8">
          <div className="flex min-w-0 items-center gap-3.5">
            <button
              type="button"
              onClick={onBack}
              aria-label="Back to lobby"
              className="inline-flex shrink-0 items-center gap-1 text-sm text-[#5A5F55] transition-colors hover:text-[#292D27]"
            >
              <ArrowLeft className="h-4 w-4" />
            </button>
            <div className="hidden items-center gap-1.5 sm:flex">
              <span className="font-serif text-lg font-semibold text-[#292D27]">
                BlameMyBot
              </span>
              <span className="h-1.5 w-1.5 bg-[#C1A33A]" aria-hidden="true" />
            </div>
            <span className="hidden text-[#292D27]/25 sm:inline" aria-hidden="true">
              /
            </span>
            <h1 className="truncate font-serif text-lg font-medium text-[#292D27]">
              {roomState.topic}
            </h1>
            <button
              type="button"
              onClick={handleCopyCode}
              title="Copy room code"
              className="rule-all inline-flex shrink-0 items-center gap-1.5 bg-[#F3ECDA] px-2 py-0.5 font-mono text-[11px] font-medium tracking-[0.14em] text-[#292D27] transition-colors hover:border-[#292D27]"
            >
              {roomId}
              {copiedCode ? (
                <Check className="h-3 w-3 text-[#3A543B]" />
              ) : (
                <Copy className="h-3 w-3 text-[#5A5F55]" />
              )}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-5">
            <span className="font-mono text-xs text-[#5A5F55]">
              Round{" "}
              <span className="font-semibold text-[#292D27]">
                {displayRound} / {effectiveMaxRounds}
              </span>
            </span>

            <div className="flex items-center gap-2.5">
              <div className="h-1.5 w-24 overflow-hidden bg-[#292D27]/15">
                <div
                  className="h-full bg-[#3A543B] transition-all duration-500 ease-out"
                  style={{
                    width: `${Math.min(100, Math.max(0, consensusPercent))}%`,
                  }}
                />
              </div>
              <span className="font-mono text-xs font-semibold text-[#3A543B]">
                {consensusPercent}%
              </span>
            </div>

            <span
              className={`inline-flex items-center gap-1.5 px-3 py-1 font-mono text-[11px] font-semibold transition-colors ${
                roomState.leaks_blocked > 0
                  ? "bg-[#C1A33A] text-[#292D27]"
                  : "rule-all bg-[#F3ECDA] text-[#292D27]"
              } ${firewallPulse ? "firewall-pulse" : ""}`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              0 Leaks · {roomState.leaks_blocked} Blocked
            </span>
          </div>
        </div>
      </header>

      <div className="mx-auto flex max-w-[1440px] flex-col md:min-h-[calc(100vh-58px)] md:flex-row">
        <aside className="rule-b w-full shrink-0 px-5 py-6 md:w-[32%] md:min-w-[260px] md:max-w-[380px] md:border-b-0 md:border-r md:border-[rgba(41,45,39,0.18)] lg:px-7">
          <div className="rule-b flex items-center justify-between pb-3">
            <h2 className="font-mono text-[11px] font-semibold uppercase tracking-[0.18em] text-[#5A5F55]">
              Participant Vaults
            </h2>
            <span className="font-mono text-[11px] text-[#5A5F55]">
              {sealedVaults.length}
            </span>
          </div>

          {revealVisible && revealData && (
            <div className="rule-b flex items-center gap-2 py-3 font-mono text-xs font-medium text-[#3A543B]">
              <ShieldCheck className="h-4 w-4 shrink-0" />
              <span>
                {revealData.zero_leaks_verified
                  ? "Zero-Leak Audit Passed"
                  : "Audit Complete — Review Flags"}{" "}
                · {revealData.leaks_blocked}{" "}
                {revealData.leaks_blocked === 1 ? "Intercept" : "Intercepts"}{" "}
                Blocked
              </span>
            </div>
          )}

          {revealError && (
            <p role="alert" className="rule-b py-3 text-xs font-medium text-[#9E472A]">
              {revealError}
            </p>
          )}

          {sealedVaults.length === 0 ? (
            <p className="rule-b py-6 text-sm text-[#5A5F55]">
              No participants sealed yet.
            </p>
          ) : (
            <ul className="rule-b divide-y divide-[rgba(41,45,39,0.18)]">
              {sealedVaults.map((vaultSummary) => {
                const statusLabel = participantStatus(vaultSummary.user_id);
                const revealed = revealVisible
                  ? revealByUser.get(vaultSummary.user_id)
                  : undefined;

                return (
                  <li key={vaultSummary.user_id} className="py-4">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        {revealed ? (
                          <Unlock className="h-3.5 w-3.5 text-[#3A543B]" />
                        ) : (
                          <Lock className="h-3.5 w-3.5 text-[#5A5F55]" />
                        )}
                        <span className="font-medium text-[#292D27]">
                          {vaultSummary.display_name}
                        </span>
                      </div>
                      <span
                        className={`font-mono text-[11px] font-medium ${
                          statusLabel === "Accepted"
                            ? "text-[#3A543B]"
                            : statusLabel === "Thinking…"
                            ? "text-[#292D27]"
                            : statusLabel === "Rejected"
                            ? "text-[#9E472A]"
                            : "text-[#5A5F55]"
                        }`}
                      >
                        {statusLabel}
                      </span>
                    </div>

                    {revealed ? (
                      <div className="mt-3 space-y-2 pl-[22px] text-sm">
                        <p className="font-mono text-sm font-semibold text-[#292D27]">
                          {formatInr(revealed.vault.max_budget_inr)} cap
                        </p>
                        {revealed.vault.hard_dealbreakers.length > 0 && (
                          <p className="text-[13px] text-[#5A5F55]">
                            <span className="font-mono text-[10px] uppercase tracking-wider text-[#292D27]">
                              Dealbreakers:{" "}
                            </span>
                            {revealed.vault.hard_dealbreakers.join(", ")}
                          </p>
                        )}
                        {revealed.vault.secret_notes && (
                          <p className="font-serif text-[14px] italic text-[#5A5F55]">
                            “{revealed.vault.secret_notes}”
                          </p>
                        )}
                        <div className="flex flex-wrap items-center gap-4 pt-1 font-mono text-[11px] font-medium">
                          <span
                            className={`inline-flex items-center gap-1 ${
                              revealed.budget_respected
                                ? "text-[#3A543B]"
                                : "text-[#9E472A]"
                            }`}
                          >
                            {revealed.budget_respected ? (
                              <Check className="h-3 w-3" />
                            ) : (
                              <AlertTriangle className="h-3 w-3" />
                            )}
                            {revealed.budget_respected
                              ? "Cap Respected"
                              : "Over Cap"}
                          </span>
                          <span
                            className={`inline-flex items-center gap-1 ${
                              revealed.public_leaks_found === 0
                                ? "text-[#3A543B]"
                                : "text-[#9E472A]"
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
                      <div className="mt-2 select-none font-mono text-[11px] tracking-wider text-[#5A5F55]/85">
                        <span className="blur-[2px]">₹ ••••</span>
                        <span className="mx-2">·</span>
                        <span>CONSTRAINTS LOCKED</span>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}

          {roomState.status === "waiting" && !autoStartDemo && (
            <div className="mt-5 space-y-4">
              <button
                type="button"
                onClick={() => setVaultFormOpen((prev) => !prev)}
                className="inline-flex items-center gap-1.5 font-mono text-xs font-medium text-[#292D27] underline-offset-4 hover:underline"
              >
                <Plus className="h-3.5 w-3.5" />
                {vaultFormOpen ? "Hide Vault Form" : "Seal Participant Vault"}
              </button>

              {vaultFormOpen && (
                <form
                  onSubmit={handleSealVault}
                  className="rule-all space-y-3 bg-[#F3ECDA] p-4"
                >
                  {vSealedFlash && (
                    <p className="font-mono text-xs font-medium text-[#3A543B]">
                      {vSealedFlash}
                    </p>
                  )}
                  {vError && (
                    <p role="alert" className="text-xs font-medium text-[#9E472A]">
                      {vError}
                    </p>
                  )}
                  <input
                    type="text"
                    aria-label="Display name"
                    value={vName}
                    onChange={(e) => setVName(e.target.value)}
                    placeholder="Display name"
                    className="w-full border-0 border-b border-[#292D27]/30 bg-transparent px-1 py-1.5 text-sm text-[#292D27] placeholder-[#5A5F55]/65 focus:border-[#292D27] focus:outline-none"
                    required
                  />
                  <input
                    type="number"
                    aria-label="Max budget in INR"
                    min={0}
                    step={50}
                    value={vBudget}
                    onChange={(e) => setVBudget(e.target.value)}
                    placeholder="Max budget (₹ / person)"
                    className="w-full border-0 border-b border-[#292D27]/30 bg-transparent px-1 py-1.5 font-mono text-sm text-[#292D27] placeholder:font-sans placeholder:text-[#5A5F55]/65 focus:border-[#292D27] focus:outline-none"
                    required
                  />
                  <input
                    type="text"
                    aria-label="Hard dealbreakers"
                    value={vDealbreakers}
                    onChange={(e) => setVDealbreakers(e.target.value)}
                    placeholder="Dealbreakers (comma-separated)"
                    className="w-full border-0 border-b border-[#292D27]/30 bg-transparent px-1 py-1.5 text-sm text-[#292D27] placeholder-[#5A5F55]/65 focus:border-[#292D27] focus:outline-none"
                  />
                  <input
                    type="text"
                    aria-label="Soft preferences"
                    value={vPreferences}
                    onChange={(e) => setVPreferences(e.target.value)}
                    placeholder="Preferences (comma-separated)"
                    className="w-full border-0 border-b border-[#292D27]/30 bg-transparent px-1 py-1.5 text-sm text-[#292D27] placeholder-[#5A5F55]/65 focus:border-[#292D27] focus:outline-none"
                  />
                  <input
                    type="text"
                    aria-label="Private notes"
                    value={vNotes}
                    onChange={(e) => setVNotes(e.target.value)}
                    placeholder="Private note (optional)"
                    className="w-full border-0 border-b border-[#292D27]/30 bg-transparent px-1 py-1.5 text-sm text-[#292D27] placeholder-[#5A5F55]/65 focus:border-[#292D27] focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={vSubmitting}
                    className="w-full bg-[#292D27] px-4 py-2 text-xs font-semibold uppercase tracking-wider text-[#E9E0C7] transition-opacity hover:opacity-90 disabled:opacity-50"
                  >
                    {vSubmitting ? "Sealing…" : "Lock Vault"}
                  </button>
                </form>
              )}

              <label className="flex cursor-pointer items-center justify-between font-mono text-[11px] text-[#5A5F55]">
                <span>Simulated mode</span>
                <input
                  type="checkbox"
                  checked={useMock}
                  onChange={(e) => setUseMock(e.target.checked)}
                  className="h-3.5 w-3.5 accent-[#292D27]"
                />
              </label>

              <button
                type="button"
                disabled={startDisabled}
                onClick={handleManualStart}
                className={`w-full px-4 py-2.5 text-sm font-semibold transition-opacity ${
                  startDisabled
                    ? "cursor-not-allowed bg-[#292D27]/20 text-[#292D27]/55"
                    : "cursor-pointer bg-[#C1A33A] text-[#292D27] hover:opacity-90"
                }`}
              >
                {starting
                  ? "Starting…"
                  : sealedVaults.length < 2
                  ? "Seal 2+ Vaults to Start"
                  : "Start Negotiation"}
              </button>
            </div>
          )}

          {canReveal && (
            <button
              type="button"
              disabled={revealLoading}
              onClick={handleToggleReveal}
              className="mt-6 inline-flex w-full items-center justify-center gap-2 bg-[#292D27] px-4 py-3 text-sm font-semibold text-[#E9E0C7] transition-opacity hover:opacity-90 disabled:opacity-55"
            >
              {revealVisible ? (
                <>
                  <EyeOff className="h-4 w-4" />
                  Hide Vaults
                </>
              ) : (
                <>
                  <Eye className="h-4 w-4" />
                  {revealLoading ? "Auditing…" : "Reveal Secret Vaults"}
                </>
              )}
            </button>
          )}
        </aside>

        <main className="min-w-0 flex-1 px-5 py-6 lg:px-10">
          {currentProposal ? (
            <section
              aria-label="Active proposal"
              className="mb-8 border-l-[3px] border-[#C1A33A] bg-[#F3ECDA] px-6 py-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] uppercase tracking-wider text-[#5A5F55]">
                    <span>
                      {roomState.status === "consensus"
                        ? "Agreed Proposal"
                        : "On the Table"}
                    </span>
                    <span>·</span>
                    <span>{currentProposal.duration_type.replace("_", " ")}</span>
                    {currentProposal.verified && (
                      <>
                        <span>·</span>
                        {currentProposal.source_url ? (
                          <a
                            href={currentProposal.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 font-semibold text-[#3A543B] hover:underline"
                          >
                            <BadgeCheck className="h-3.5 w-3.5" />
                            Verified · {currentProposal.source.replace("_", " ")}
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        ) : (
                          <span className="inline-flex items-center gap-1 font-semibold text-[#3A543B]">
                            <BadgeCheck className="h-3.5 w-3.5" />
                            Verified · {currentProposal.source.replace("_", " ")}
                          </span>
                        )}
                      </>
                    )}
                  </div>

                  <h2 className="mt-1.5 font-serif text-[28px] font-medium leading-tight text-[#292D27]">
                    {currentProposal.title}
                  </h2>
                  <p className="mt-0.5 text-sm text-[#5A5F55]">
                    {currentProposal.location}
                  </p>
                </div>

                <div className="shrink-0 text-right">
                  <p className="font-mono text-2xl font-semibold text-[#292D27]">
                    {formatInr(currentProposal.estimated_cost_per_person)}
                  </p>
                  <p className="font-mono text-[11px] text-[#5A5F55]">
                    / person
                  </p>
                </div>
              </div>

              {currentProposal.highlights.length > 0 && (
                <p className="mt-3.5 text-sm text-[#5A5F55]">
                  {currentProposal.highlights.slice(0, 3).join("  ·  ")}
                </p>
              )}
            </section>
          ) : (
            <div className="rule-b mb-6 pb-4 text-sm text-[#5A5F55]">
              {roomState.status === "waiting"
                ? "Seal at least two vaults or start the run to open the table."
                : "Awaiting the opening proposal."}
            </div>
          )}

          {streamError && (
            <div
              role="alert"
              className="mb-6 border-l-[3px] border-[#9E472A] bg-[#F3ECDA] px-4 py-3 text-sm font-medium text-[#9E472A]"
            >
              {streamError}
            </div>
          )}

          <ol
            aria-label="Negotiation minutes"
            className="divide-y divide-[rgba(41,45,39,0.18)]"
          >
            {feedItems.map((item) => {
              if (item.kind === "firewall") {
                const cats = item.event.violation_categories.join(", ");
                const article = articleFor(cats);
                const resolution =
                  item.event.resolved_by === "rewrite"
                    ? "rewrote the turn safely"
                    : "replaced it with a safe fallback";
                return (
                  <li
                    key={item.key}
                    className="my-2 flex items-center gap-3 border-l-[3px] border-[#C1A33A] bg-[#C1A33A]/20 px-4 py-3 text-sm text-[#292D27]"
                  >
                    <ShieldAlert className="h-4 w-4 shrink-0 text-[#292D27]" />
                    <span>
                      Privacy Firewall intercepted {article}{" "}
                      <code className="font-mono text-xs font-semibold text-[#292D27]">
                        {cats}
                      </code>{" "}
                      leak from{" "}
                      <span className="font-semibold">
                        {item.event.display_name}
                      </span>{" "}
                      and {resolution}.
                    </span>
                  </li>
                );
              }

              if (item.kind === "complete") {
                const isConsensus = item.status === "consensus";
                return (
                  <li key={item.key} className="pt-6">
                    {isConsensus ? (
                      <div className="bg-[#292D27] px-6 py-6 text-[#E9E0C7]">
                        <div className="flex flex-wrap items-start justify-between gap-4">
                          <div className="max-w-2xl">
                            <p className="font-mono text-[11px] font-semibold uppercase tracking-[0.18em] text-[#C1A33A]">
                              Agreement Reached
                            </p>
                            <p className="mt-2 text-[15.5px] leading-relaxed text-[#E9E0C7]/90">
                              {item.finalSummary || finalSummary}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={handleToggleReveal}
                            disabled={revealLoading}
                            className="inline-flex shrink-0 items-center gap-2 bg-[#C1A33A] px-4 py-2.5 text-sm font-semibold text-[#292D27] transition-opacity hover:opacity-90"
                          >
                            <Eye className="h-4 w-4" />
                            {revealVisible ? "Hide Vaults" : "Reveal Secret Vaults"}
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="border-l-[3px] border-[#9E472A] bg-[#F3ECDA] px-6 py-6">
                        <div className="flex flex-wrap items-start justify-between gap-4">
                          <div className="max-w-2xl">
                            <p className="font-mono text-[11px] font-semibold uppercase tracking-[0.18em] text-[#9E472A]">
                              No Overlap — Hard Constraints Protected
                            </p>
                            <p className="mt-2 text-[15.5px] leading-relaxed text-[#292D27]">
                              {item.finalSummary || finalSummary}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={handleToggleReveal}
                            disabled={revealLoading}
                            className="inline-flex shrink-0 items-center gap-2 bg-[#292D27] px-4 py-2.5 text-sm font-semibold text-[#E9E0C7] transition-opacity hover:opacity-90"
                          >
                            <Eye className="h-4 w-4" />
                            {revealVisible ? "Hide Vaults" : "Reveal Secret Vaults"}
                          </button>
                        </div>
                      </div>
                    )}
                  </li>
                );
              }

              const { move } = item;
              return (
                <li
                  key={item.key}
                  className="grid grid-cols-1 gap-2 py-5 sm:grid-cols-[88px_1fr] sm:gap-5"
                >
                  <div className="flex items-center gap-2 sm:flex-col sm:items-start sm:gap-1">
                    <span className="font-mono text-xs font-medium text-[#5A5F55]">
                      R{move.round_number}
                    </span>
                    <span
                      className={`font-mono text-[10px] font-semibold uppercase tracking-[0.14em] ${actionColor(
                        move.action
                      )}`}
                    >
                      {move.action}
                    </span>
                  </div>

                  <div className="min-w-0">
                    <p className="font-semibold text-[#292D27]">
                      {move.display_name}
                    </p>
                    <p className="mt-1 text-[15.5px] leading-relaxed text-[#292D27]/90">
                      {move.public_message}
                    </p>
                    {move.proposal && (
                      <p className="mt-2 font-mono text-xs text-[#5A5F55]">
                        ↳ Table updated: {move.proposal.title} ·{" "}
                        {formatInr(move.proposal.estimated_cost_per_person)}
                      </p>
                    )}
                  </div>
                </li>
              );
            })}

            {activeThinking && (
              <li className="flex items-center gap-2.5 py-4 font-mono text-xs text-[#5A5F55]">
                <span
                  className="pulse-dot h-2 w-2 rounded-full bg-[#C1A33A]"
                  aria-hidden="true"
                />
                {activeThinking.display_name}&apos;s bot is drafting a move…
              </li>
            )}

            {mediatingMessage && (
              <li className="flex items-center gap-2.5 py-4 font-mono text-xs text-[#292D27]">
                <span
                  className="pulse-dot h-2 w-2 rounded-full bg-[#292D27]"
                  aria-hidden="true"
                />
                {mediatingMessage}
              </li>
            )}
          </ol>

          <div ref={feedEndRef} />
        </main>
      </div>
    </div>
  );
}
