"""Step 3: Choose the game format that best suits the retrieved facts.

Calibrated against real multi-article Wikipedia feature distributions using
three interpretable, non-overlapping signals:
- `timeline`: explicit chronological topic intent + year density (only when >= 5 years exist).
- `grouping`: breadth across multiple articles (low `top_share`) + category/list cues.
- `clues`: one dominant, focused article (high `top_share`) without chronological intent.

Supports `planner` (default) and `random` modes for A/B evaluation.
"""

from __future__ import annotations

import logging
import random
import re

from app.games.registry import list_format_names
from app.pipeline.models import InterestProfile, SourcePassage
from app.pipeline.retriever import count_year_mentions

logger = logging.getLogger(__name__)

_CHRONO_PATTERN = re.compile(
    r"\b(history|evolution|timeline|century|era|war|origins|rise|fall|race|revolution|dynasty|development)\b"
)
_BREADTH_PATTERN = re.compile(
    r"\b(types|kinds|styles|genres|cuisines|cuisine|composers|elements|teams|planets|dishes|instruments|species|list|series|world|system|universe|franchise|collection)\b"
)


def _score_formats(profile: InterestProfile, sources: list[SourcePassage]) -> dict[str, float]:
    """Score each game format using calibrated Wikipedia article structure signals."""
    combined = "\n".join(s.extract for s in sources)
    total_chars = max(len(combined), 1)
    k_chars = max(total_chars / 1000.0, 1.0)

    unique_years = count_year_mentions(combined)
    year_density = unique_years / k_chars
    article_count = len(sources)
    top_share = max((s.char_count for s in sources), default=0) / total_chars

    # Read ONLY the user's canonical topic (not profiler-invented subtopics like "History")
    topic_lower = profile.topic.lower()
    topic_has_chrono = bool(_CHRONO_PATTERN.search(topic_lower))
    topic_has_breadth = bool(_BREADTH_PATTERN.search(topic_lower))

    timeline_score = (
        ((24.0 if topic_has_chrono else 0.0) + min(year_density * 4.5, 16.0))
        if unique_years >= 5
        else 0.0
    )

    grouping_score = (
        (18.0 if topic_has_breadth else 0.0)
        + ((1.0 - top_share) * 32.0)
        + (6.0 if article_count >= 3 else 0.0)
    )

    exact_title_match = any(
        s.title.strip().lower() == topic_lower
        for s in sources
    )

    clues_score = (
        (top_share * 30.0)
        + (6.0 if not topic_has_chrono and not topic_has_breadth else 0.0)
        + (4.0 if exact_title_match and top_share >= 0.45 else 0.0)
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
    recent_formats: list[str] | None = None,
) -> str:
    """Pick a registered game format (rotating formats when replaying the same topic)."""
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

    # Rotate away from recently played formats on the SAME topic so replays feel fresh
    if recent_formats:
        fresh = [fmt for fmt in available if fmt not in recent_formats[: len(available) - 1]]
        if fresh:
            picked = max(fresh, key=lambda fmt: eligible[fmt])
        else:
            last_played = recent_formats[0]
            others = [fmt for fmt in available if fmt != last_played]
            picked = max(others, key=lambda fmt: eligible[fmt]) if others else max(eligible, key=lambda fmt: eligible[fmt])
        logger.info(
            "planner_decision mode=planner_rotate topic=%r recent=%s format=%s scores=%s",
            profile.topic,
            recent_formats,
            picked,
            eligible,
        )
        return picked

    picked = max(eligible, key=lambda fmt: eligible[fmt])
    logger.info(
        "planner_decision mode=planner topic=%r format=%s scores=%s",
        profile.topic,
        picked,
        eligible,
    )
    return picked
