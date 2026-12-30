from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

DurationType = Literal["day_trip", "overnight", "dinner", "weekend"]
MoveAction = Literal["PROPOSE", "COUNTER", "ACCEPT", "REJECT"]
RoomStatus = Literal["waiting", "negotiating", "mediating", "consensus", "deadlocked"]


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
