from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

DurationType = Literal["day_trip", "overnight", "dinner", "weekend"]
MoveAction = Literal["PROPOSE", "COUNTER", "ACCEPT", "REJECT"]
RoomStatus = Literal["waiting", "negotiating", "mediating", "consensus", "deadlocked"]
VenueSource = Literal["tavily", "google_places", "local_cache"]
ProposalSource = Literal["tavily", "google_places", "local_cache", "unverified"]
ViolationCategory = Literal[
    "exact_budget",
    "budget_cap_hint",
    "secret_notes",
    "verbatim_dealbreaker",
]


class SecretVault(BaseModel):
    """Strictly private user constraints; never stored on RoomState."""

    model_config = ConfigDict(extra="forbid")

    user_id: str
    display_name: str
    max_budget_inr: int = Field(ge=0)
    hard_dealbreakers: list[str] = Field(default_factory=list)
    soft_preferences: list[str] = Field(default_factory=list)
    secret_notes: str = ""


class Proposal(BaseModel):
    """Public group plan proposal shared on the room board."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: str
    title: str
    location: str
    estimated_cost_per_person: int = Field(ge=0)
    duration_type: DurationType
    highlights: list[str] = Field(default_factory=list)
    proposed_by: str
    verified: bool = False
    source: ProposalSource = "unverified"
    source_url: Optional[str] = None


class AgentMove(BaseModel):
    """Internal agent move containing private satisfaction metadata."""

    model_config = ConfigDict(extra="forbid")

    round_number: int = Field(ge=0)
    user_id: str
    display_name: str
    action: MoveAction
    public_message: str
    proposal: Optional[Proposal] = None
    private_satisfaction_score: int = Field(ge=1, le=10)


class PublicMove(BaseModel):
    """Publicly visible move without private_satisfaction_score."""

    model_config = ConfigDict(extra="forbid")

    round_number: int = Field(ge=0)
    user_id: str
    display_name: str
    action: MoveAction
    public_message: str
    proposal: Optional[Proposal] = None


class FirewallEvent(BaseModel):
    """Publicly safe privacy firewall audit event (never stores raw leaked values)."""

    model_config = ConfigDict(extra="forbid")

    round_number: int = Field(ge=0)
    user_id: str
    display_name: str
    violation_categories: list[ViolationCategory] = Field(default_factory=list)
    resolved_by: Literal["rewrite", "safe_fallback"]


class RoomState(BaseModel):
    """Strictly PUBLIC room board state. Must never store SecretVault objects."""

    model_config = ConfigDict(extra="forbid")

    room_id: str
    topic: str
    participant_ids: list[str] = Field(default_factory=list)
    participant_names: dict[str, str] = Field(default_factory=dict)
    current_proposal: Optional[Proposal] = None
    proposal_history: list[Proposal] = Field(default_factory=list)
    public_transcript: list[PublicMove] = Field(default_factory=list)
    round_count: int = Field(default=0, ge=0)
    leaks_blocked: int = Field(default=0, ge=0)
    firewall_events: list[FirewallEvent] = Field(default_factory=list)
    status: RoomStatus = "waiting"


class PrivateScore(BaseModel):
    """Strictly private mediator evaluation score for a single proposal."""

    model_config = ConfigDict(extra="forbid")

    user_id: str
    proposal_id: str
    score: int = Field(ge=0, le=10)
    private_reason: str


class PrivateScoreBatch(BaseModel):
    """Structured LLM output wrapper for batch private proposal scoring."""

    model_config = ConfigDict(extra="forbid")

    scores: list[PrivateScore] = Field(default_factory=list)


class VenueCandidate(BaseModel):
    """Grounded real-world venue option returned by the venue grounding tool."""

    model_config = ConfigDict(extra="forbid")

    venue_id: str
    name: str
    location: str
    estimated_cost_per_person: int = Field(ge=0)
    duration_type: DurationType
    highlights: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    rating: Optional[float] = None
    source: VenueSource = "local_cache"
    source_url: Optional[str] = None


class SealedVaultSummary(BaseModel):
    """Public confirmation that a participant's vault is locked (zero private data)."""

    model_config = ConfigDict(extra="forbid")

    user_id: str
    display_name: str
    vault_locked: bool = True


class CreateRoomRequest(BaseModel):
    """Payload to create a new negotiation room."""

    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1)
    max_rounds: int = Field(default=6, ge=1, le=20)


class StartNegotiationRequest(BaseModel):
    """Payload to start negotiation for a room."""

    model_config = ConfigDict(extra="forbid")

    use_mock: bool = False


class LaunchDemoRequest(BaseModel):
    """Optional payload when launching a 1-click demo preset."""

    model_config = ConfigDict(extra="forbid")

    auto_start: bool = False
    use_mock: bool = False


class DemoPresetSummary(BaseModel):
    """Public summary metadata for a 1-click demo preset."""

    model_config = ConfigDict(extra="forbid")

    preset_id: str
    title: str
    topic: str
    description: str
    participant_names: list[str] = Field(default_factory=list)


class VaultRevealItem(BaseModel):
    """Post-negotiation audit entry for one participant."""

    model_config = ConfigDict(extra="forbid")

    vault: SecretVault
    budget_respected: bool
    public_leaks_found: int = Field(ge=0)


class RevealAuditResponse(BaseModel):
    """Gated post-consensus / post-deadlock Reveal Toggle audit payload."""

    model_config = ConfigDict(extra="forbid")

    room_id: str
    status: RoomStatus
    final_proposal: Optional[Proposal] = None
    leaks_blocked: int = Field(ge=0)
    zero_leaks_verified: bool
    participants: list[VaultRevealItem] = Field(default_factory=list)
