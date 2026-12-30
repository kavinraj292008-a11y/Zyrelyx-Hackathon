from __future__ import annotations

import json
import os
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Optional

import httpx

try:
    from .models import DurationType, Proposal, VenueCandidate
except ImportError:
    from models import DurationType, Proposal, VenueCandidate

_DEFAULT_CACHE_PATH = Path(__file__).resolve().parent / "data" / "venue_cache.json"

_PRICE_LEVEL_INR_MAP: dict[str, int] = {
    "PRICE_LEVEL_FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 800,
    "PRICE_LEVEL_MODERATE": 1800,
    "PRICE_LEVEL_EXPENSIVE": 3800,
    "PRICE_LEVEL_VERY_EXPENSIVE": 6000,
}

_GENERIC_MATCH_WORDS = frozenset(
    {
        "chennai",
        "tamil",
        "nadu",
        "india",
        "trip",
        "day",
        "outing",
        "weekend",
        "overnight",
        "getaway",
        "retreat",
        "drive",
        "tour",
        "visit",
        "plan",
        "luxury",
        "resort",
        "beach",
        "coastal",
        "coast",
        "road",
        "east",
        "ecr",
        "dinner",
        "lunch",
        "brunch",
        "cafe",
        "kitchen",
        "restaurant",
        "table",
        "lounge",
        "bistro",
        "rooftop",
        "pure",
        "veg",
        "south",
        "indian",
        "multi",
        "cuisine",
        "with",
        "and",
        "the",
        "for",
        "near",
    }
)


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text.lower())).strip()


def _infer_duration_type(topic: str, duration_hint: Optional[str]) -> DurationType:
    combined = f"{duration_hint or ''} {topic}".lower()
    if any(word in combined for word in ("dinner", "restaurant", "cafe", "rooftop", "bistro", "dining")):
        return "dinner"
    if "overnight" in combined:
        return "overnight"
    if "day trip" in combined or "day_trip" in combined or "day outing" in combined:
        return "day_trip"
    if "weekend" in combined:
        return "weekend"
    return "day_trip"


def _extract_cost_estimate(text: str, default_cost: int) -> int:
    match = re.search(r"(?:₹|rs\.?|inr)\s*([\d,]+)", text, re.IGNORECASE)
    if match:
        raw = match.group(1).replace(",", "")
        if raw.isdigit():
            val = int(raw)
            if 100 <= val <= 50000:
                return val
    return default_cost


class VenueGroundingService:
    """Public venue grounding tool using Tavily -> Google Places -> curated local cache."""

    def __init__(self, cache_path: Optional[Path] = None) -> None:
        self._cache_path = cache_path or _DEFAULT_CACHE_PATH
        self._local_cache: list[VenueCandidate] = self._load_local_cache()

    def _load_local_cache(self) -> list[VenueCandidate]:
        if not self._cache_path.exists():
            return []
        raw_items = json.loads(self._cache_path.read_text(encoding="utf-8"))
        return [VenueCandidate.model_validate(item) for item in raw_items]

    def search_venues(
        self,
        topic: str,
        duration_hint: Optional[str] = None,
        max_results: int = 5,
    ) -> list[VenueCandidate]:
        """Search real venues using ONLY public inputs (never pass private vaults or budgets)."""
        query = topic.strip()
        if duration_hint and duration_hint.strip().lower() not in query.lower():
            query = f"{query} {duration_hint.strip()}"

        candidates: list[VenueCandidate] = []
        tavily_key = os.getenv("TAVILY_API_KEY", "").strip()
        places_key = os.getenv("GOOGLE_PLACES_API_KEY", "").strip()

        if tavily_key:
            candidates = self._search_tavily(query, tavily_key, duration_hint, max_results)
        elif places_key:
            candidates = self._search_google_places(query, places_key, duration_hint, max_results)

        if len(candidates) < min(3, max_results):
            fallback = self._search_local_cache(topic, duration_hint, max_results)
            existing_ids = {item.venue_id for item in candidates}
            existing_names = {_normalize_text(item.name) for item in candidates}
            for item in fallback:
                if item.venue_id not in existing_ids and _normalize_text(item.name) not in existing_names:
                    candidates.append(item)
                    existing_ids.add(item.venue_id)
                    existing_names.add(_normalize_text(item.name))
                if len(candidates) >= max_results:
                    break

        return candidates[:max_results]

    def _search_tavily(
        self,
        query: str,
        api_key: str,
        duration_hint: Optional[str],
        max_results: int,
    ) -> list[VenueCandidate]:
        try:
            from tavily import TavilyClient

            client = TavilyClient(api_key=api_key)
            response = client.search(query=query, max_results=max_results, timeout=6)
        except Exception:
            return []

        raw_results = response.get("results", []) if isinstance(response, dict) else []
        default_duration = _infer_duration_type(query, duration_hint)
        default_cost = 1200 if default_duration == "dinner" else 2200
        candidates: list[VenueCandidate] = []

        for idx, item in enumerate(raw_results[:max_results], start=1):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            snippet = str(item.get("content", "")).strip()
            url = item.get("url")
            if not title:
                continue
            candidates.append(
                VenueCandidate(
                    venue_id=f"tavily-{idx}",
                    name=title[:90],
                    location=query[:80],
                    estimated_cost_per_person=_extract_cost_estimate(
                        f"{title} {snippet}", default_cost
                    ),
                    duration_type=default_duration,
                    highlights=[snippet[:140]] if snippet else ["Web-verified venue option"],
                    tags=[tok for tok in _normalize_text(query).split() if len(tok) >= 3][:6],
                    rating=None,
                    source="tavily",
                    source_url=str(url) if url else None,
                )
            )
        return candidates

    def _search_google_places(
        self,
        query: str,
        api_key: str,
        duration_hint: Optional[str],
        max_results: int,
    ) -> list[VenueCandidate]:
        url = "https://places.googleapis.com/v1/places:searchText"
        headers = {
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": (
                "places.id,places.displayName,places.formattedAddress,"
                "places.rating,places.priceLevel,places.googleMapsUri"
            ),
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "textQuery": query,
            "maxResultCount": max_results,
        }
        try:
            resp = httpx.post(url, headers=headers, json=body, timeout=6.0)
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            return []

        default_duration = _infer_duration_type(query, duration_hint)
        default_cost = 1200 if default_duration == "dinner" else 2200
        candidates: list[VenueCandidate] = []

        for place in data.get("places", [])[:max_results]:
            if not isinstance(place, dict):
                continue
            display_name_obj = place.get("displayName") or {}
            name = (
                display_name_obj.get("text", "")
                if isinstance(display_name_obj, dict)
                else str(display_name_obj)
            ).strip()
            if not name:
                continue
            price_level = str(place.get("priceLevel", "")).strip()
            cost = _PRICE_LEVEL_INR_MAP.get(price_level, default_cost)
            rating_val = place.get("rating")
            rating = float(rating_val) if isinstance(rating_val, (int, float)) else None
            address = str(place.get("formattedAddress", query)).strip()
            maps_uri = place.get("googleMapsUri")
            place_id = str(place.get("id") or f"places-{len(candidates) + 1}")

            candidates.append(
                VenueCandidate(
                    venue_id=place_id,
                    name=name,
                    location=address,
                    estimated_cost_per_person=cost,
                    duration_type=default_duration,
                    highlights=[f"Google Places rated {rating:.1f}" if rating else "Verified on Google Places"],
                    tags=[tok for tok in _normalize_text(query).split() if len(tok) >= 3][:6],
                    rating=rating,
                    source="google_places",
                    source_url=str(maps_uri) if maps_uri else None,
                )
            )
        return candidates

    def _search_local_cache(
        self,
        topic: str,
        duration_hint: Optional[str],
        max_results: int,
    ) -> list[VenueCandidate]:
        if not self._local_cache:
            return []

        inferred_duration = _infer_duration_type(topic, duration_hint)
        is_dinner_query = inferred_duration == "dinner"
        query_tokens = {
            tok
            for tok in _normalize_text(f"{topic} {duration_hint or ''}").split()
            if len(tok) >= 3
        }

        scored: list[tuple[tuple[int, int, int, float], VenueCandidate]] = []
        for idx, candidate in enumerate(self._local_cache):
            cand_is_dinner = candidate.duration_type == "dinner"
            mode_match = 1 if (cand_is_dinner == is_dinner_query) else 0
            exact_duration = (
                1
                if duration_hint
                and candidate.duration_type == _normalize_text(duration_hint).replace(" ", "_")
                else 0
            )
            searchable = _normalize_text(
                f"{candidate.name} {candidate.location} {' '.join(candidate.tags)} {' '.join(candidate.highlights)}"
            ).split()
            overlap = len(query_tokens & set(searchable))
            rating = candidate.rating or 0.0
            scored.append(((mode_match, exact_duration, overlap, rating - idx * 0.01), candidate))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [candidate.model_copy(deep=True) for _, candidate in scored[:max_results]]


def _distinctive_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in _normalize_text(text).split()
        if len(tok) >= 4 and tok not in _GENERIC_MATCH_WORDS
    }


def _match_score(proposal: Proposal, candidate: VenueCandidate) -> float:
    prop_title = _normalize_text(proposal.title)
    prop_loc = _normalize_text(proposal.location)
    cand_name = _normalize_text(candidate.name)
    cand_loc = _normalize_text(candidate.location)

    if prop_title and cand_name:
        if prop_title == cand_name:
            return 1.0
        if len(prop_title) >= 8 and (prop_title in cand_name or cand_name in prop_title):
            return 0.92

    title_ratio = SequenceMatcher(None, prop_title, cand_name).ratio() if (prop_title and cand_name) else 0.0
    if title_ratio >= 0.65:
        return title_ratio

    prop_tokens = _distinctive_tokens(f"{proposal.title} {proposal.location}")
    cand_tokens = _distinctive_tokens(f"{candidate.name} {candidate.location}")
    overlap = prop_tokens & cand_tokens
    if overlap:
        # Match distinctive place/venue names (e.g., Mahabalipuram, Covelong, Pondicherry, Yelagiri, Sannidhi).
        cand_name_tokens = _distinctive_tokens(candidate.name)
        if prop_loc and _distinctive_tokens(prop_loc) & cand_name_tokens:
            return 0.8 + 0.02 * len(overlap)
        if len(overlap) >= 2:
            return 0.78 + 0.02 * len(overlap)
        if _distinctive_tokens(proposal.title) & cand_name_tokens:
            return 0.68

    if prop_loc and cand_loc and prop_loc in cand_loc and _distinctive_tokens(prop_loc):
        return 0.66
    return 0.0


def ground_proposal(proposal: Proposal, candidates: list[VenueCandidate]) -> Proposal:
    """Attach grounding metadata if proposal matches a candidate; snap wildly off costs (>35%)."""
    if not candidates:
        return proposal

    best_candidate: Optional[VenueCandidate] = None
    best_score = 0.0
    for candidate in candidates:
        score = _match_score(proposal, candidate)
        if score > best_score:
            best_score = score
            best_candidate = candidate

    if best_candidate is None or best_score < 0.65:
        return proposal

    cost = proposal.estimated_cost_per_person
    ref_cost = best_candidate.estimated_cost_per_person
    if ref_cost > 0 and abs(cost - ref_cost) / ref_cost > 0.35:
        cost = ref_cost

    return proposal.model_copy(
        update={
            "verified": True,
            "source": best_candidate.source,
            "source_url": best_candidate.source_url,
            "estimated_cost_per_person": cost,
        }
    )
