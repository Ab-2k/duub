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


def test_planner_balances_3_article_space_race_and_focused_entity() -> None:
    """Regression test: 3-article Wikipedia extracts should not always default to grouping."""
    space_profile = InterestProfile(
        topic="Space Race",
        subtopics=["Satellites", "Human spaceflight", "Moon landing", "Orbital stations"],
        difficulty="medium",
        search_queries=["Space Race"],
    )
    dated_extract = (
        "1957 Sputnik 1. 1958 Explorer 1. 1959 Luna 2. 1961 Yuri Gagarin. 1962 John Glenn. "
        "1963 Valentina Tereshkova. 1965 Alexei Leonov. 1966 Luna 9. 1968 Apollo 8. "
        "1969 Apollo 11 Moon. 1971 Salyut 1. 1973 Skylab. 1975 Apollo Soyuz. "
        + ("Cold War rivalry between United States and Soviet Union. " * 20)
    )
    space_sources = [
        SourcePassage(title="Space Race", url="https://en.wikipedia.org/wiki/Space_Race", extract=dated_extract),
        SourcePassage(title="Apollo program", url="https://en.wikipedia.org/wiki/Apollo_program", extract="1961 1967 1969 1972 " + "Neil Armstrong Buzz Aldrin Michael Collins " * 20),
        SourcePassage(title="Soviet space program", url="https://en.wikipedia.org/wiki/Soviet_space_program", extract="1955 1957 1961 1971 1986 " + "Sergei Korolev Baikonur Cosmodrome " * 20),
    ]
    assert choose_format(space_profile, space_sources, planner_mode="planner") == "timeline"

    uni_profile = InterestProfile(
        topic="Maulana Azad National Institute of Technology",
        subtopics=["Engineering programs", "Campus life", "Alumni"],
        difficulty="medium",
        search_queries=["MANIT Bhopal"],
    )
    uni_sources = [
        SourcePassage(
            title="Maulana Azad National Institute of Technology",
            url="https://en.wikipedia.org/wiki/MANIT",
            extract="Public technical university located in Bhopal, Madhya Pradesh, India. Founded in 1960. " * 30,
        ),
        SourcePassage(
            title="National Institutes of Technology",
            url="https://en.wikipedia.org/wiki/NIT",
            extract="Group of autonomous public engineering institutes across India. " * 25,
        ),
        SourcePassage(
            title="Bhopal",
            url="https://en.wikipedia.org/wiki/Bhopal",
            extract="Capital city of Madhya Pradesh known as City of Lakes. " * 20,
        ),
    ]
    assert choose_format(uni_profile, uni_sources, planner_mode="planner") == "clues"

    # Profiler-added "History" subtopic must NOT turn a spread movie topic into a timeline
    movie_profile = InterestProfile(
        topic="Avengers: Doomsday",
        subtopics=["Cast", "History", "Development"],
        difficulty="medium",
        search_queries=["Avengers: Doomsday"],
    )
    movie_sources = [
        SourcePassage(title="Avengers: Doomsday", url="https://en.wikipedia.org/wiki/A", extract="2024 2025 2026 " + "x" * 2700),
        SourcePassage(title="Marvel Cinematic Universe", url="https://en.wikipedia.org/wiki/B", extract="2008 2012 2018 2019 " + "y" * 2600),
        SourcePassage(title="Doctor Doom", url="https://en.wikipedia.org/wiki/C", extract="1962 2005 2015 " + "z" * 2500),
    ]
    assert choose_format(movie_profile, movie_sources, planner_mode="planner") == "grouping"


def test_planner_rotates_formats_on_repeat_same_topic() -> None:
    profile = InterestProfile(
        topic="Ada Lovelace",
        subtopics=["Analytical Engine"],
        difficulty="medium",
        search_queries=["Ada Lovelace"],
    )
    sources = [
        SourcePassage(
            title="Ada Lovelace",
            url="https://en.wikipedia.org/wiki/Ada_Lovelace",
            extract="English mathematician known for her work on the Analytical Engine. " * 30,
        )
    ]
    first = choose_format(profile, sources, planner_mode="planner")
    assert first == "clues"

    second = choose_format(profile, sources, planner_mode="planner", recent_formats=["clues"])
    assert second != "clues"

    third = choose_format(profile, sources, planner_mode="planner", recent_formats=[second, "clues"])
    assert third not in {"clues", second}
