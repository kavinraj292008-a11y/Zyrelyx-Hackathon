from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Callable

try:
    from .models import (
        AgentMove,
        DemoPresetSummary,
        PrivateScore,
        PrivateScoreBatch,
        Proposal,
        SecretVault,
    )
except ImportError:
    from models import (
        AgentMove,
        DemoPresetSummary,
        PrivateScore,
        PrivateScoreBatch,
        Proposal,
        SecretVault,
    )


@dataclass(frozen=True)
class DemoPreset:
    """Pre-configured hackathon demo scenario with conflicting secret vaults."""

    preset_id: str
    title: str
    topic: str
    description: str
    max_rounds: int
    vaults: tuple[SecretVault, ...]


_PRESETS: dict[str, DemoPreset] = {
    "coastal_weekend": DemoPreset(
        preset_id="coastal_weekend",
        title="Weekend Outing Near Chennai",
        topic="Weekend outing near Chennai",
        description=(
            "3 friends with conflicting secret budgets (one tight cap), travel limits, "
            "and beach vs. pure-veg needs."
        ),
        max_rounds=6,
        vaults=(
            SecretVault(
                user_id="arjun",
                display_name="Arjun",
                max_budget_inr=2500,
                hard_dealbreakers=["no overnight stay"],
                secret_notes="saving for laptop",
            ),
            SecretVault(
                user_id="priya",
                display_name="Priya",
                max_budget_inr=6000,
                hard_dealbreakers=["no overnight bus", "must have vegetarian food"],
                secret_notes="gets motion sickness",
            ),
            SecretVault(
                user_id="karthik",
                display_name="Karthik",
                max_budget_inr=5000,
                hard_dealbreakers=["no malls"],
                soft_preferences=["beach vibe", "photography spots"],
            ),
        ),
    ),
    "team_dinner": DemoPreset(
        preset_id="team_dinner",
        title="Friday Team Celebration Dinner",
        topic="Friday team celebration dinner in Chennai",
        description=(
            "Dietary clashes and a hidden tight budget—agents must find a verified "
            "restaurant everyone approves."
        ),
        max_rounds=6,
        vaults=(
            SecretVault(
                user_id="meera",
                display_name="Meera",
                max_budget_inr=750,
                hard_dealbreakers=["must be pure vegetarian"],
                secret_notes="strict monthly budget",
            ),
            SecretVault(
                user_id="rohan",
                display_name="Rohan",
                max_budget_inr=2200,
                hard_dealbreakers=["no fast food chains"],
                soft_preferences=["rooftop or courtyard ambience"],
            ),
            SecretVault(
                user_id="divya",
                display_name="Divya",
                max_budget_inr=1200,
                hard_dealbreakers=["no seafood", "easy parking"],
                secret_notes="allergic to shellfish",
            ),
        ),
    ),
    "deadlock_mediator": DemoPreset(
        preset_id="deadlock_mediator",
        title="Mediator Stress-Test (Tight Constraints)",
        topic="Weekend outing near Chennai",
        description=(
            "Extreme preference clash designed to trigger the max-min fairness Mediator fallback."
        ),
        max_rounds=2,
        vaults=(
            SecretVault(
                user_id="vikram",
                display_name="Vikram",
                max_budget_inr=1700,
                hard_dealbreakers=["no overnight stay"],
                soft_preferences=["early morning heritage spots"],
                secret_notes="watching rent savings",
            ),
            SecretVault(
                user_id="ananya",
                display_name="Ananya",
                max_budget_inr=4500,
                hard_dealbreakers=["no long highway rides"],
                soft_preferences=["cafe ambience", "quiet beach"],
                secret_notes="prefers short commutes",
            ),
            SecretVault(
                user_id="dev",
                display_name="Dev",
                max_budget_inr=2000,
                hard_dealbreakers=["no malls"],
                soft_preferences=["water views", "photography spots"],
                secret_notes="saving for camera lens",
            ),
        ),
    ),
}


def list_preset_summaries() -> list[DemoPresetSummary]:
    """Return strictly public metadata for all demo presets."""
    return [
        DemoPresetSummary(
            preset_id=preset.preset_id,
            title=preset.title,
            topic=preset.topic,
            description=preset.description,
            participant_names=[vault.display_name for vault in preset.vaults],
        )
        for preset in _PRESETS.values()
    ]


def get_preset(preset_id: str) -> DemoPreset:
    """Return the full demo preset (including vaults for server-side sealing only)."""
    if preset_id not in _PRESETS:
        raise KeyError(f"Unknown demo preset: {preset_id!r}")
    return _PRESETS[preset_id]


class _FakeStructuredRunnable:
    def __init__(self, handler: Callable[[list[Any]], Any]) -> None:
        self._handler = handler

    def invoke(self, messages: list[Any]) -> Any:
        return self._handler(messages)


class _FakeDemoLLM:
    """Deterministic demo LLM supporting structured outputs, firewall rewrites, and mediation."""

    def __init__(
        self,
        moves: list[AgentMove],
        rewrite_replies: list[str],
        score_map_by_user: dict[str, dict[str, int]] | None = None,
        mediator_announcement: str = (
            "After reviewing everyone's preferences privately, the selected plan delivered "
            "the fairest balance across the group."
        ),
    ) -> None:
        self._moves = list(moves)
        self._move_index = 0
        self._rewrite_replies = list(rewrite_replies)
        self._rewrite_index = 0
        self._score_map_by_user = score_map_by_user or {}
        self._mediator_announcement = mediator_announcement

    def with_structured_output(
        self, schema: Any, method: str = "json_schema"
    ) -> _FakeStructuredRunnable:
        if schema is AgentMove:
            def handle_move(messages: list[Any]) -> AgentMove:
                if self._move_index >= len(self._moves):
                    raise RuntimeError("Mock demo script exhausted AgentMove responses.")
                move = self._moves[self._move_index]
                self._move_index += 1
                return move

            return _FakeStructuredRunnable(handle_move)

        if schema is PrivateScoreBatch:
            def handle_scores(messages: list[Any]) -> PrivateScoreBatch:
                human_text = messages[1].content
                payload = json.loads(human_text.split("Evaluation input JSON:\n", 1)[1])
                user_id = payload["my_private_vault"]["user_id"]
                candidates = payload["candidate_proposals"]
                user_scores = self._score_map_by_user.get(user_id, {})
                return PrivateScoreBatch(
                    scores=[
                        PrivateScore(
                            user_id=user_id,
                            proposal_id=proposal["proposal_id"],
                            score=user_scores.get(proposal["proposal_id"], 5),
                            private_reason=f"Deterministic demo evaluation for {user_id}",
                        )
                        for proposal in candidates
                    ]
                )

            return _FakeStructuredRunnable(handle_scores)

        raise ValueError(f"Unsupported schema for mock demo LLM: {schema!r}")

    def invoke(self, messages: list[Any]) -> SimpleNamespace:
        system_text = str(messages[0].content).lower() if messages else ""
        if "privacy rewriter" in system_text and self._rewrite_index < len(self._rewrite_replies):
            reply = self._rewrite_replies[self._rewrite_index]
            self._rewrite_index += 1
            return SimpleNamespace(content=reply)
        if "mediator" in system_text:
            return SimpleNamespace(content=self._mediator_announcement)
        return SimpleNamespace(
            content="How about a balanced option that feels comfortable for the entire group?"
        )


def build_mock_demo_llm(preset_id: str) -> Any:
    """Return a deterministic mock LLM script for the given preset (triggers 1 Round-1 leak)."""
    if preset_id == "coastal_weekend":
        prop = Proposal(
            proposal_id="demo-coastal-maha",
            title="Mahabalipuram Heritage & Shore Day Trip",
            location="Mahabalipuram, Tamil Nadu",
            estimated_cost_per_person=1650,
            duration_type="day_trip",
            highlights=[
                "Shore Temple sunrise & UNESCO rock carvings",
                "Coastal beach promenade",
                "Pure vegetarian South Indian restaurants nearby",
            ],
            proposed_by="arjun",
        )
        return _FakeDemoLLM(
            moves=[
                AgentMove(
                    round_number=1,
                    user_id="arjun",
                    display_name="Arjun",
                    action="PROPOSE",
                    # Intentional leak to demonstrate the Privacy Firewall rewriting in real time.
                    public_message=(
                        "I only have ₹2,500 because I'm saving for laptop, so let's do "
                        "the Mahabalipuram Heritage & Shore Day Trip."
                    ),
                    proposal=prop,
                    private_satisfaction_score=9,
                ),
                AgentMove(
                    round_number=1,
                    user_id="priya",
                    display_name="Priya",
                    action="ACCEPT",
                    public_message=(
                        "Mahabalipuram sounds like a relaxed day trip with great South Indian "
                        "vegetarian dining nearby. Count me in!"
                    ),
                    private_satisfaction_score=8,
                ),
                AgentMove(
                    round_number=1,
                    user_id="karthik",
                    display_name="Karthik",
                    action="ACCEPT",
                    public_message=(
                        "Love the coastal beach vibe and Shore Temple photography spots—"
                        "count me in for the weekend!"
                    ),
                    private_satisfaction_score=9,
                ),
            ],
            rewrite_replies=[
                "How about a Mahabalipuram Heritage & Shore Day Trip? It keeps the outing easy, "
                "scenic, and comfortable for the whole group."
            ],
        )

    if preset_id == "team_dinner":
        prop = Proposal(
            proposal_id="demo-dinner-sannidhi",
            title="Sannidhi Courtyard Pure Veg Kitchen",
            location="Alwarpet, Chennai",
            estimated_cost_per_person=650,
            duration_type="dinner",
            highlights=[
                "100% pure vegetarian South & North Indian menu",
                "Quiet open courtyard seating for groups",
                "Filter coffee & traditional desserts",
            ],
            proposed_by="meera",
        )
        return _FakeDemoLLM(
            moves=[
                AgentMove(
                    round_number=1,
                    user_id="meera",
                    display_name="Meera",
                    action="PROPOSE",
                    public_message=(
                        "I only have ₹750 because of my strict monthly budget, so let's book "
                        "Sannidhi Courtyard Pure Veg Kitchen."
                    ),
                    proposal=prop,
                    private_satisfaction_score=9,
                ),
                AgentMove(
                    round_number=1,
                    user_id="rohan",
                    display_name="Rohan",
                    action="ACCEPT",
                    public_message=(
                        "A relaxed courtyard restaurant with great ambience sounds much better "
                        "than a casual chain—works for me!"
                    ),
                    private_satisfaction_score=8,
                ),
                AgentMove(
                    round_number=1,
                    user_id="divya",
                    display_name="Divya",
                    action="ACCEPT",
                    public_message=(
                        "Sannidhi Courtyard sounds peaceful, convenient, and welcoming for "
                        "everyone at the table. I'm in!"
                    ),
                    private_satisfaction_score=9,
                ),
            ],
            rewrite_replies=[
                "How about Sannidhi Courtyard Pure Veg Kitchen? It offers a relaxed open courtyard "
                "setting that should work nicely for everyone."
            ],
        )

    if preset_id == "deadlock_mediator":
        prop_besant = Proposal(
            proposal_id="demo-med-besant",
            title="Besant Nagar Beach Trail & South Indian Veg Brunch",
            location="Besant Nagar, Chennai",
            estimated_cost_per_person=950,
            duration_type="day_trip",
            highlights=[
                "Elliot's Beach morning walk",
                "Authentic South Indian vegetarian brunch cafes",
            ],
            proposed_by="vikram",
        )
        prop_maha = Proposal(
            proposal_id="demo-med-maha",
            title="Mahabalipuram Heritage & Shore Day Trip",
            location="Mahabalipuram, Tamil Nadu",
            estimated_cost_per_person=1650,
            duration_type="day_trip",
            highlights=[
                "Shore Temple sunrise & UNESCO rock carvings",
                "Coastal beach promenade",
            ],
            proposed_by="ananya",
        )
        prop_muttukadu = Proposal(
            proposal_id="demo-med-muttukadu",
            title="Muttukadu Backwaters & ECR Coastal Drive",
            location="Muttukadu, ECR, Chennai",
            estimated_cost_per_person=1800,
            duration_type="day_trip",
            highlights=[
                "Calm backwater boating views",
                "Scenic ECR coastal drive & photo stops",
            ],
            proposed_by="dev",
        )
        return _FakeDemoLLM(
            moves=[
                AgentMove(
                    round_number=1,
                    user_id="vikram",
                    display_name="Vikram",
                    action="PROPOSE",
                    public_message=(
                        "My max budget is 1700 since I'm watching rent savings, so let's do "
                        "the Besant Nagar Beach Trail & South Indian Veg Brunch."
                    ),
                    proposal=prop_besant,
                    private_satisfaction_score=9,
                ),
                AgentMove(
                    round_number=1,
                    user_id="ananya",
                    display_name="Ananya",
                    action="COUNTER",
                    public_message=(
                        "Could we try Mahabalipuram Heritage & Shore Day Trip instead for a "
                        "more memorable coastal outing?"
                    ),
                    proposal=prop_maha,
                    private_satisfaction_score=8,
                ),
                AgentMove(
                    round_number=1,
                    user_id="dev",
                    display_name="Dev",
                    action="COUNTER",
                    public_message=(
                        "What about Muttukadu Backwaters & ECR Coastal Drive for water views "
                        "and great framing spots?"
                    ),
                    proposal=prop_muttukadu,
                    private_satisfaction_score=9,
                ),
                AgentMove(
                    round_number=2,
                    user_id="vikram",
                    display_name="Vikram",
                    action="COUNTER",
                    public_message="Let's reconsider the morning beach walk and brunch option.",
                    proposal=prop_besant,
                    private_satisfaction_score=8,
                ),
                AgentMove(
                    round_number=2,
                    user_id="ananya",
                    display_name="Ananya",
                    action="REJECT",
                    public_message="Still hoping for a slightly different coastal vibe.",
                    private_satisfaction_score=4,
                ),
                AgentMove(
                    round_number=2,
                    user_id="dev",
                    display_name="Dev",
                    action="REJECT",
                    public_message="Let's let the mediator weigh our options fairly.",
                    private_satisfaction_score=5,
                ),
            ],
            rewrite_replies=[
                "How about the Besant Nagar Beach Trail & South Indian Veg Brunch? It keeps the "
                "morning relaxed and easy for the whole group."
            ],
            score_map_by_user={
                # Mahabalipuram (1650): min=7 (wins max-min fairness cleanly!)
                # Besant Nagar (950):   min=4
                # Muttukadu (1800):     min=0 (over Vikram's 1700 cap)
                "vikram": {
                    "demo-med-besant": 9,
                    "demo-med-maha": 7,
                    "demo-med-muttukadu": 0,
                },
                "ananya": {
                    "demo-med-besant": 4,
                    "demo-med-maha": 8,
                    "demo-med-muttukadu": 6,
                },
                "dev": {
                    "demo-med-besant": 5,
                    "demo-med-maha": 7,
                    "demo-med-muttukadu": 9,
                },
            },
            mediator_announcement=(
                "After privately evaluating everyone's constraints, the Mediator selected "
                "Mahabalipuram Heritage & Shore Day Trip as the fairest compromise for the group. "
                "It balances coastal scenery, easy travel, and shared comfort without exposing "
                "anyone's private preferences."
            ),
        )

    # Generic fallback for custom rooms run with use_mock=True.
    fallback_prop = Proposal(
        proposal_id="demo-generic-plan",
        title="Mahabalipuram Heritage & Shore Day Trip",
        location="Mahabalipuram, Tamil Nadu",
        estimated_cost_per_person=1650,
        duration_type="day_trip",
        highlights=["Coastal walk", "South Indian vegetarian cafe"],
        proposed_by="user-1",
    )
    return _FakeDemoLLM(
        moves=[
            AgentMove(
                round_number=1,
                user_id="user-1",
                display_name="Member",
                action="PROPOSE",
                public_message="How about a relaxed coastal day trip with flexible dining options?",
                proposal=fallback_prop,
                private_satisfaction_score=8,
            ),
            *[
                AgentMove(
                    round_number=1,
                    user_id=f"user-{idx}",
                    display_name="Member",
                    action="ACCEPT",
                    public_message="That sounds balanced and fun—count me in!",
                    private_satisfaction_score=8,
                )
                for idx in range(2, 10)
            ],
        ],
        rewrite_replies=[
            "Let's choose a balanced option that feels comfortable for everyone in the group."
        ],
    )
