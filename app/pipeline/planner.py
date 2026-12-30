"""Step 3: Choose the game format that best suits the retrieved facts.

Supports two modes for A/B evaluation:
- `planner`: scores each format using normalized, length-independent features
  so multi-article retrieval (3 Wikipedia extracts) doesn't bias toward `grouping`.
- `random`: uniform random choice among registered plug-ins.
"""

from __future__ import annotations

import logging
import random
import re

from app.games.registry import list_format_names
from app.pipeline.models import InterestProfile, SourcePassage
from app.pipeline.retriever import count_year_mentions

logger = logging.getLogger(__name__)


def _norm(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9\s]", " ", value.lower()).split())


def _score_formats(profile: InterestProfile, sources: list[SourcePassage]) -> dict[str, float]:
    """Compute normalized suitability scores from retrieved Wikipedia extracts."""
    combined = "\n".join(s.extract for s in sources)
    total_chars = max(len(combined), 1)
    k_chars = max(total_chars / 1000.0, 1.0)

    unique_years = count_year_mentions(combined)
    year_density = unique_years / k_chars
    article_count = len(sources)
    subtopic_count = len(profile.subtopics)

    topic_text = (profile.topic + " " + " ".join(profile.subtopics)).lower()
    chronology_keywords = len(
        re.findall(
            r"\b(history|evolution|timeline|century|era|war|origins|rise|fall|race|development|movement)\b",
            topic_text,
        )
    )
    breadth_keywords = len(
        re.findall(
            r"\b(types|kinds|styles|genres|cuisines|composers|elements|teams|planets|dishes|instruments|species|list|series|world)\b",
            topic_text,
        )
    )

    named_entities = len(set(re.findall(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b", combined)))
    entity_density = named_entities / k_chars

    top_chars = max((s.char_count for s in sources), default=0)
    top_share = top_chars / total_chars
    norm_topic = _norm(profile.topic)
    exact_title_match = any(
        _norm(s.title) == norm_topic or norm_topic in _norm(s.title)
        for s in sources
    )

    # Timeline: strong date density + explicit chronological topic cues
    timeline_score = (
        min(unique_years * 0.9, 18.0)
        + min(year_density * 4.5, 16.0)
        + min(chronology_keywords * 8.0, 16.0)
    )

    # Grouping: dense named entities + broad multi-category cues (not raw article count alone)
    grouping_score = (
        min(entity_density * 2.2, 16.0)
        + min(subtopic_count * 2.0, 10.0)
        + (6.0 if article_count >= 2 else 0.0)
        + min(breadth_keywords * 7.0, 14.0)
    )

    # Clues: single recognizable subject (exact Wikipedia article match) with low date density
    clues_score = (
        (14.0 if exact_title_match else 4.0)
        + (top_share * 14.0)
        + (10.0 if year_density < 2.5 else 0.0)
        + (6.0 if chronology_keywords == 0 and breadth_keywords == 0 else 0.0)
    )

    return {
        "timeline": round(timeline_score, 2),
        "grouping": round(grouping_score, 2),
        "clues": round(clues_score, 2),
    }


def choose_format(
    profile: InterestProfile,
    sources: list[SourcePassage],
    *,
    planner_mode: str = "planner",
    forced_format: str | None = None,
    rng: random.Random | None = None,
) -> str:
    """Pick a registered game format."""
    available = list_format_names()
    if not available:
        raise RuntimeError("No game plug-ins are registered.")

    if forced_format:
        if forced_format not in available:
            raise ValueError(f"Requested format {forced_format!r} is not enabled. Available: {available}")
        return forced_format

    if planner_mode == "random":
        chooser = rng or random.Random()
        picked = chooser.choice(available)
        logger.info("planner_decision mode=random topic=%r format=%s", profile.topic, picked)
        return picked

    scores = _score_formats(profile, sources)
    eligible = {fmt: scores.get(fmt, 0.0) for fmt in available}
    picked = max(eligible, key=lambda fmt: eligible[fmt])
    logger.info(
        "planner_decision mode=planner topic=%r format=%s scores=%s",
        profile.topic,
        picked,
        eligible,
    )
    return picked
