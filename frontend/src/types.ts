export type DurationType = "day_trip" | "overnight" | "dinner" | "weekend";
export type MoveAction = "PROPOSE" | "COUNTER" | "ACCEPT" | "REJECT";
export type RoomStatus =
  | "waiting"
  | "negotiating"
  | "mediating"
  | "consensus"
  | "deadlocked";
export type ProposalSource =
  | "tavily"
  | "google_places"
  | "local_cache"
  | "unverified";
export type ViolationCategory =
  | "exact_budget"
  | "budget_cap_hint"
  | "secret_notes"
  | "verbatim_dealbreaker";

export interface SecretVault {
  user_id: string;
  display_name: string;
  max_budget_inr: number;
  hard_dealbreakers: string[];
  soft_preferences: string[];
  secret_notes: string;
}

export interface Proposal {
  proposal_id: string;
  title: string;
  location: string;
  estimated_cost_per_person: number;
  duration_type: DurationType;
  highlights: string[];
  proposed_by: string;
  verified: boolean;
  source: ProposalSource;
  source_url: string | null;
}

export interface PublicMove {
  round_number: number;
  user_id: string;
  display_name: string;
  action: MoveAction;
  public_message: string;
  proposal: Proposal | null;
}

export interface FirewallEvent {
  round_number: number;
  user_id: string;
  display_name: string;
  violation_categories: ViolationCategory[];
  resolved_by: "rewrite" | "safe_fallback";
}

export interface RoomState {
  room_id: string;
  topic: string;
  participant_ids: string[];
  participant_names: Record<string, string>;
  current_proposal: Proposal | null;
  proposal_history: Proposal[];
  public_transcript: PublicMove[];
  round_count: number;
  leaks_blocked: number;
  firewall_events: FirewallEvent[];
  status: RoomStatus;
}

export interface SealedVaultSummary {
  user_id: string;
  display_name: string;
  vault_locked: boolean;
}

export interface DemoPresetSummary {
  preset_id: string;
  title: string;
  topic: string;
  description: string;
  participant_names: string[];
}

export interface VaultRevealItem {
  vault: SecretVault;
  budget_respected: boolean;
  public_leaks_found: number;
}

export interface RevealAuditResponse {
  room_id: string;
  status: RoomStatus;
  final_proposal: Proposal | null;
  leaks_blocked: number;
  zero_leaks_verified: boolean;
  participants: VaultRevealItem[];
}

export interface HealthResponse {
  status: string;
  llm_configured: boolean;
  venue_provider: "tavily" | "google_places" | "local_cache";
}

export interface RoomSnapshotEvent {
  type: "room_snapshot";
  room_id: string;
  room_state: RoomState;
  sealed_vaults: SealedVaultSummary[];
  consensus_percent: number;
  final_summary: string;
  can_reveal: boolean;
}

export interface AgentThinkingEvent {
  type: "agent_thinking";
  room_id: string;
  round_number: number;
  user_id: string;
  display_name: string;
}

export interface FirewallBlockedEvent {
  type: "firewall_blocked";
  room_id: string;
  event: FirewallEvent;
  leaks_blocked: number;
}

export interface MovePostedEvent {
  type: "move_posted";
  room_id: string;
  move: PublicMove;
  current_proposal: Proposal | null;
  acceptances: Record<string, string>;
  consensus_percent: number;
  round_count: number;
}

export interface MediatingStartedEvent {
  type: "mediating_started";
  room_id: string;
  message: string;
}

export interface NegotiationCompleteEvent {
  type: "negotiation_complete";
  room_id: string;
  status: RoomStatus;
  final_proposal: Proposal | null;
  final_summary: string;
  leaks_blocked: number;
  can_reveal: boolean;
}

export interface ErrorEvent {
  type: "error";
  room_id: string;
  message: string;
}

export type WsEvent =
  | RoomSnapshotEvent
  | AgentThinkingEvent
  | FirewallBlockedEvent
  | MovePostedEvent
  | MediatingStartedEvent
  | NegotiationCompleteEvent
  | ErrorEvent;
