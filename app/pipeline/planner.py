"""Step 3: Choose the game format that best suits the retrieved facts.

Supports two modes for A/B evaluation:
- `planner`: scores each format using interpretable features of the retrieved
  Wikipedia text (distinct years, topic breadth, single-entity focus).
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


def _score_formats(profile: InterestProfile, sources: list[SourcePassage]) -> dict[str, float]:
    """Compute lightweight, explainable suitability scores from retrieved text."""
    combined = "\n".join(s.extract for s in sources)
    unique_years = count_year_mentions(combined)
    article_count = len(sources)
    subtopic_count = len(profile.subtopics)

    # Check if text has strong chronological cues (history, timeline, dates)
    topic_lower = (profile.topic + " " + " ".join(profile.subtopics)).lower()
    chronology_keywords = len(
        re.findall(r"\b(history|evolution|timeline|century|era|war|origins|rise|fall|race)\b", topic_lower)
    )
    # Count list-like/multi-entity richness (capitalized multi-word phrases)
    named_entities = len(set(re.findall(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b", combined)))

    # Heuristic scores (easy to inspect and defend in interviews)
    timeline_score = (unique_years * 1.1) + (chronology_keywords * 6.0)
    grouping_score = (article_count * 4.5) + (subtopic_count * 3.0) + min(named_entities * 0.45, 18.0)

    # Single dominant rich article favors progressive Guess-from-Clues
    top_share = (max((s.char_count for s in sources), default=0) / max(len(combined), 1))
    clues_score = (top_share * 22.0) + (6.0 if chronology_keywords == 0 else 0.0) + (3.0 if unique_years < 8 else 0.0)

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
