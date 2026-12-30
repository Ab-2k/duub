"""Unit tests for the format planner and random-mode A/B toggle."""

from __future__ import annotations

import random

from app.pipeline.models import InterestProfile, SourcePassage
from app.pipeline.planner import choose_format


def test_planner_picks_timeline_for_dated_history_topic() -> None:
    profile = InterestProfile(
        topic="History of Aviation",
        subtopics=["Early flight", "Jet era", "Spaceflight"],
        difficulty="medium",
        search_queries=["History of aviation"],
    )
    sources = [
        SourcePassage(
            title="History of aviation",
            url="https://en.wikipedia.org/wiki/History_of_aviation",
            extract=(
                "1903 Wright brothers flew. 1909 Blériot crossed. 1919 transatlantic. "
                "1927 Lindbergh. 1939 first jet. 1947 sound barrier. 1957 Sputnik. "
                "1969 Apollo 11. 1970 Boeing 747. 1976 Concorde. 1981 Shuttle. 2003 final Concorde."
            ),
        )
    ]
    assert choose_format(profile, sources, planner_mode="planner") == "timeline"


def test_planner_picks_clues_for_single_dominant_undated_entity() -> None:
    profile = InterestProfile(
        topic="Photosynthesis",
        subtopics=["Chlorophyll"],
        difficulty="medium",
        search_queries=["Photosynthesis"],
    )
    sources = [
        SourcePassage(
            title="Photosynthesis",
            url="https://en.wikipedia.org/wiki/Photosynthesis",
            extract="A detailed biological explanation of light reactions and carbon fixation. " * 40,
        )
    ]
    assert choose_format(profile, sources, planner_mode="planner") == "clues"


def test_planner_picks_grouping_for_multi_source_entities() -> None:
    profile = InterestProfile(
        topic="World Cuisines",
        subtopics=["Noodles", "Sauces", "Spices", "Breads", "Desserts"],
        difficulty="medium",
        search_queries=["List of cuisines"],
    )
    text_block = (
        "Pad Thai, Ramen Noodle, Peking Duck, Beef Wellington, Butter Chicken, "
        "Tacos Pastor, Paella Valenciana, Clam Chowder, Miso Soup, French Onion, "
        "Cacio Pepe, Banoffee Pie, Creme Brulee, Tiramisu Cake, Masala Dosa, "
        "Panna Cotta, Black Forest, Peking Ravioli, Sweet Potato, Sticky Rice."
    )
    sources = [
        SourcePassage(title=f"Cuisine {i}", url=f"https://en.wikipedia.org/wiki/C{i}", extract=text_block)
        for i in range(3)
    ]
    assert choose_format(profile, sources, planner_mode="planner") == "grouping"


def test_random_mode_covers_all_formats() -> None:
    profile = InterestProfile(
        topic="Space Race",
        subtopics=["Apollo"],
        difficulty="medium",
        search_queries=["Space Race"],
    )
    sources = [SourcePassage(title="Space Race", url="https://en.wikipedia.org/wiki/Space_Race", extract="x" * 1500)]
    rng = random.Random(42)
    picks = {choose_format(profile, sources, planner_mode="random", rng=rng) for _ in range(30)}
    assert picks == {"timeline", "grouping", "clues"}
