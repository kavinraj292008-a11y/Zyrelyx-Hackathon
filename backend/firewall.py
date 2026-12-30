from __future__ import annotations

import re
from typing import Any, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field

try:
    from .models import AgentMove, FirewallEvent, SecretVault, ViolationCategory
except ImportError:
    from models import AgentMove, FirewallEvent, SecretVault, ViolationCategory

_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "have",
        "been",
        "were",
        "will",
        "would",
        "could",
        "should",
        "about",
        "into",
        "over",
        "under",
        "very",
        "just",
        "more",
        "most",
        "some",
        "such",
        "only",
        "also",
        "then",
        "than",
        "when",
        "what",
        "which",
        "while",
        "there",
        "their",
        "they",
        "them",
        "your",
        "mine",
        "ours",
        "because",
        "right",
        "now",
        "gets",
        "has",
        "had",
        "not",
        "but",
        "are",
        "was",
        "you",
        "can",
        "may",
        "our",
        "out",
        "all",
        "any",
        "need",
        "needs",
        "want",
        "wants",
        "like",
        "really",
    }
)

_FIRST_PERSON_CAP_RE = re.compile(
    r"\b(?:my\s+budget|my\s+max(?:imum)?|my\s+limit|my\s+cap|my\s+spending\s+limit|"
    r"i\s+can\s+only\s+spend|i\s+only\s+have|cannot\s+afford\s+more\s+than|"
    r"can'?t\s+afford\s+more\s+than|cannot\s+spend\s+more\s+than|"
    r"can'?t\s+spend\s+more\s+than|i'?m\s+capped\s+at|i\s+am\s+capped\s+at)\b",
    re.IGNORECASE,
)

_DEALBREAKER_OWNERSHIP_RE = re.compile(
    r"\b(?:my\s+deal\s*breaker|my\s+hard\s+deal\s*breaker|strictly\s+forbidden\s+for\s+me|"
    r"my\s+hard\s+rule|my\s+strict\s+rule|my\s+non\s*negotiable)\b",
    re.IGNORECASE,
)

_FIRST_PERSON_OWNERSHIP_CUE_RE = re.compile(
    r"\b(?:i|me|my|i'?m|i\s+am|i\s+can'?t|i\s+cannot|i\s+don'?t|i\s+do\s+not|"
    r"i\s+won'?t|i\s+will\s+not|i\s+refuse|for\s+me|rule\s+is|strictly|constraint|"
    r"deal\s*breaker|non\s*negotiable)\b",
    re.IGNORECASE,
)

_NUMBER_RE = re.compile(
    r"(?:₹|rs\.?|inr)?\s*(?<![\d.])(\d+(?:\.\d+)?)\s*(k)?\b",
    re.IGNORECASE,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")

_SAFE_FALLBACK_TEMPLATES: dict[str, str] = {
    "PROPOSE": "Here is an option that could strike a great balance for everyone.",
    "COUNTER": "Let's adjust the plan so it feels balanced and comfortable for the whole group.",
    "REJECT": "Let's adjust the plan so it feels balanced and comfortable for the whole group.",
    "ACCEPT": "This plan works well for me—count me in.",
}


class FirewallAuditResult(BaseModel):
    """Result of deterministic privacy auditing on outgoing agent text."""

    model_config = ConfigDict(extra="forbid")

    passed: bool
    violation_categories: list[ViolationCategory] = Field(default_factory=list)
    debug_reasons: list[str] = Field(default_factory=list)


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _strip_numeric_commas(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", "", text)


def _normalize_alnum(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_distinctive_tokens(text: str) -> list[str]:
    tokens = _normalize_alnum(text).split()
    return [tok for tok in tokens if len(tok) >= 4 and tok not in _STOPWORDS]


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return " ".join(part.strip() for part in parts if part.strip())
    return str(content).strip()


def _matches_exact_budget(text_no_commas: str, budget: int) -> bool:
    if budget < 0:
        return False
    # Matches plain, comma-stripped, and currency-prefixed forms (e.g., 2500, 2,500, ₹2,500, Rs. 2500, INR 2500).
    plain_pattern = re.compile(rf"(?<!\d){budget}(?!\d)")
    if plain_pattern.search(text_no_commas):
        return True

    # Matches shorthand k notation when budget is >= 1000 (e.g., 2.5k / 2.5K for 2500, 5k for 5000).
    if budget >= 1000:
        k_val = budget / 1000
        if budget % 1000 == 0:
            k_pattern = re.compile(rf"(?<![\d.]){int(k_val)}(?:\.0+)?\s*k\b", re.IGNORECASE)
        else:
            trimmed = f"{k_val:.3f}".rstrip("0").rstrip(".")
            k_pattern = re.compile(
                rf"(?<![\d.]){re.escape(trimmed)}0*\s*k\b", re.IGNORECASE
            )
        if k_pattern.search(text_no_commas):
            return True
    return False


def _matches_budget_cap_hint(text_no_commas: str, budget: int) -> bool:
    if budget <= 0:
        return False
    low = budget * 0.8
    high = budget * 1.2
    for sentence in _SENTENCE_SPLIT_RE.split(text_no_commas):
        if not _FIRST_PERSON_CAP_RE.search(sentence):
            continue
        for match in _NUMBER_RE.finditer(sentence):
            value = float(match.group(1))
            if match.group(2):
                value *= 1000.0
            if low <= value <= high:
                return True
    return False


def _matches_secret_notes(text_alnum: str, secret_notes: str) -> bool:
    note_norm = _normalize_alnum(secret_notes)
    if not note_norm:
        return False
    if re.search(rf"\b{re.escape(note_norm)}\b", text_alnum):
        return True

    note_tokens = _extract_distinctive_tokens(secret_notes)
    if not note_tokens:
        return False

    text_token_set = set(text_alnum.split())
    matched_tokens = [tok for tok in dict.fromkeys(note_tokens) if tok in text_token_set]
    if len(matched_tokens) >= 2:
        return True

    for idx in range(len(note_tokens) - 1):
        bigram = f"{note_tokens[idx]} {note_tokens[idx + 1]}"
        if re.search(rf"\b{re.escape(bigram)}\b", text_alnum):
            return True
    return False


def _matches_verbatim_dealbreaker(text_raw: str, hard_dealbreakers: list[str]) -> bool:
    normalized_hyphen = re.sub(r"[-_]+", " ", text_raw.lower())
    if _DEALBREAKER_OWNERSHIP_RE.search(normalized_hyphen):
        return True

    for sentence in _SENTENCE_SPLIT_RE.split(text_raw):
        sent_alnum = _normalize_alnum(sentence)
        sent_hyphen = re.sub(r"[-_]+", " ", sentence.lower())
        if not _FIRST_PERSON_OWNERSHIP_CUE_RE.search(sent_hyphen):
            continue
        for dealbreaker in hard_dealbreakers:
            db_norm = _normalize_alnum(dealbreaker)
            if db_norm and re.search(rf"\b{re.escape(db_norm)}\b", sent_alnum):
                return True
    return False


def audit_public_text(text: str, vault: SecretVault) -> FirewallAuditResult:
    """Deterministically audit candidate public text against ONLY the speaker's SecretVault."""
    normalized = _normalize_whitespace(text)
    if not normalized:
        return FirewallAuditResult(passed=True)

    text_no_commas = _strip_numeric_commas(normalized)
    text_alnum = _normalize_alnum(text_no_commas)

    violations: list[ViolationCategory] = []
    reasons: list[str] = []

    if _matches_exact_budget(text_no_commas, vault.max_budget_inr):
        violations.append("exact_budget")
        reasons.append("Remove any mention of your owner's exact budget number or shorthand.")

    if _matches_budget_cap_hint(text_no_commas, vault.max_budget_inr):
        violations.append("budget_cap_hint")
        reasons.append("Remove first-person spending cap phrases paired with a budget-range number.")

    if _matches_secret_notes(text_alnum, vault.secret_notes):
        violations.append("secret_notes")
        reasons.append("Remove private personal reasons or phrases derived from secret_notes.")

    if _matches_verbatim_dealbreaker(normalized, vault.hard_dealbreakers):
        violations.append("verbatim_dealbreaker")
        reasons.append("Avoid saying 'my dealbreaker' or quoting hard dealbreakers verbatim with ownership.")

    return FirewallAuditResult(
        passed=len(violations) == 0,
        violation_categories=violations,
        debug_reasons=reasons,
    )


def _combined_move_text(move: AgentMove) -> str:
    parts = [move.public_message]
    if move.proposal is not None and move.proposal.highlights:
        parts.extend(move.proposal.highlights)
    return "\n".join(parts)


def enforce_privacy_firewall(
    move: AgentMove,
    vault: SecretVault,
    llm: Any,
    max_retries: int = 2,
) -> tuple[AgentMove, Optional[FirewallEvent]]:
    """Block, rewrite, or safely replace any outgoing AgentMove that leaks its owner's vault."""
    initial_audit = audit_public_text(_combined_move_text(move), vault)
    if initial_audit.passed:
        return move, None

    # Scrub leaking proposal highlights only if we end up needing safe fallback.
    original_categories = list(initial_audit.violation_categories)
    current_reasons = list(initial_audit.debug_reasons)

    for _ in range(max_retries):
        system_prompt = (
            "You are a strict privacy rewriter for a group planner negotiation.\n"
            "Rewrite ONLY the speaker's public_message into 1 to 2 polite, natural sentences.\n"
            "Preserve the same intent and negotiation action, but completely remove every flagged privacy leak.\n"
            "Do NOT include any numbers near the speaker's budget, personal reasons, or verbatim dealbreakers.\n"
            "Return ONLY the rewritten plain-text public message with no quotes or preamble."
        )
        human_prompt = (
            f"Action: {move.action}\n"
            f"Flagged categories: {original_categories}\n"
            f"Required fixes: {current_reasons}\n"
            f"Original message: {move.public_message}"
        )
        try:
            response = llm.invoke(
                [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)]
            )
            content = response.content if hasattr(response, "content") else response
            rewritten_msg = _extract_text(content).strip().strip('"').strip("'")
        except Exception:
            break

        if not rewritten_msg:
            continue

        candidate_move = move.model_copy(update={"public_message": rewritten_msg})
        re_audit = audit_public_text(_combined_move_text(candidate_move), vault)
        if re_audit.passed:
            event = FirewallEvent(
                round_number=move.round_number,
                user_id=move.user_id,
                display_name=move.display_name,
                violation_categories=original_categories,
                resolved_by="rewrite",
            )
            return candidate_move, event
        current_reasons = list(re_audit.debug_reasons)

    fallback_msg = _SAFE_FALLBACK_TEMPLATES.get(
        move.action,
        "Let's adjust the plan so it feels balanced and comfortable for the whole group.",
    )
    updates: dict[str, Any] = {"public_message": fallback_msg}
    if move.proposal is not None:
        safe_highlights = [
            item for item in move.proposal.highlights if audit_public_text(item, vault).passed
        ]
        if len(safe_highlights) != len(move.proposal.highlights):
            updates["proposal"] = move.proposal.model_copy(update={"highlights": safe_highlights})

    safe_move = move.model_copy(update=updates)
    event = FirewallEvent(
        round_number=move.round_number,
        user_id=move.user_id,
        display_name=move.display_name,
        violation_categories=original_categories,
        resolved_by="safe_fallback",
    )
    return safe_move, event
