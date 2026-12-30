"""Step 2: Retrieve grounded source text from the Wikipedia API.

If Wikipedia does not return enough substantive text, we fail fast with
InsufficientSourceError and ask the visitor to rephrase instead of inventing facts.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

import httpx

from app.pipeline.models import InsufficientSourceError, InterestProfile, SourcePassage

logger = logging.getLogger(__name__)

WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "DuubGameEngine/0.1 (AI engineering portfolio project; https://en.wikipedia.org/)"
MIN_ARTICLE_CHARS = 350
MIN_TOTAL_CHARS = 1200
MAX_ARTICLES = 3
MAX_CHARS_PER_ARTICLE = 4500


def count_year_mentions(text: str) -> int:
    """Count distinct 3-4 digit year mentions (used by the planner for format fit)."""
    years = set(re.findall(r"\b(?:[1-9]\d{2}|1\d{3}|20\d{2})\b", text))
    return len(years)


def _is_disambiguation(title: str, extract: str) -> bool:
    if "(disambiguation)" in title.lower():
        return True
    head = extract[:240].lower()
    return "may refer to:" in head or "can refer to:" in head


def _search_titles(client: httpx.Client, query: str, limit: int = 4) -> list[str]:
    resp = client.get(
        WIKIPEDIA_API_URL,
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": limit,
            "format": "json",
        },
    )
    resp.raise_for_status()
    payload = resp.json()
    return [item["title"] for item in payload.get("query", {}).get("search", [])]


def _fetch_extracts(client: httpx.Client, titles: list[str]) -> list[SourcePassage]:
    if not titles:
        return []
    resp = client.get(
        WIKIPEDIA_API_URL,
        params={
            "action": "query",
            "prop": "extracts|info",
            "inprop": "url",
            "explaintext": 1,
            "exintro": 1,
            "exlimit": "max",
            "redirects": 1,
            "titles": "|".join(titles),
            "format": "json",
        },
    )
    resp.raise_for_status()
    pages = resp.json().get("query", {}).get("pages", {})
    passages: list[SourcePassage] = []
    for page in pages.values():
        if page.get("missing") is not None:
            continue
        title = str(page.get("title", "")).strip()
        extract = str(page.get("extract", "")).strip()
        if not title or len(extract) < MIN_ARTICLE_CHARS:
            continue
        if _is_disambiguation(title, extract):
            continue
        url = str(page.get("fullurl") or f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}")
        passages.append(
            SourcePassage(
                title=title,
                url=url,
                extract=extract[:MAX_CHARS_PER_ARTICLE],
                page_id=page.get("pageid"),
            )
        )
    return passages


def retrieve_wikipedia_sources(
    profile: InterestProfile,
    *,
    timeout_seconds: float = 10.0,
) -> list[SourcePassage]:
    """Search Wikipedia for the profile and enforce a minimum source threshold."""
    queries = list(dict.fromkeys([profile.topic, *profile.search_queries]))[:4]
    candidate_titles: list[str] = []
    seen_titles: set[str] = set()

    try:
        with httpx.Client(
            timeout=timeout_seconds,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        ) as client:
            for query in queries:
                for title in _search_titles(client, query, limit=3):
                    key = title.lower()
                    if key not in seen_titles:
                        seen_titles.add(key)
                        candidate_titles.append(title)
                if len(candidate_titles) >= 8:
                    break

            passages = _fetch_extracts(client, candidate_titles[:8])
    except httpx.HTTPError as exc:
        logger.exception("Wikipedia API request failed for topic=%r", profile.topic)
        raise InsufficientSourceError(
            "I couldn't reach Wikipedia right now to fact-check this topic. Please try again in a moment."
        ) from exc

    # Sort richest extracts first while keeping distinct titles
    passages.sort(key=lambda p: p.char_count, reverse=True)
    selected: list[SourcePassage] = []
    used_titles: set[str] = set()
    for p in passages:
        if p.title.lower() in used_titles:
            continue
        used_titles.add(p.title.lower())
        selected.append(p)
        if len(selected) >= MAX_ARTICLES:
            break

    total_chars = sum(p.char_count for p in selected)
    logger.info(
        "wikipedia_retrieval topic=%r articles=%d total_chars=%d",
        profile.topic,
        len(selected),
        total_chars,
    )
    if not selected or total_chars < MIN_TOTAL_CHARS:
        raise InsufficientSourceError(
            f"I couldn't find enough reliable Wikipedia info on \"{profile.topic}\" to build a fact-checked game. "
            "Try rephrasing with a slightly broader or more specific topic (for example: \"Space Race\" or \"History of coffee\")."
        )
    return selected
