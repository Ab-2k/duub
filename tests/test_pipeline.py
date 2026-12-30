"""End-to-end pipeline & API tests using a fake LLMProvider and fake retriever."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Type

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import get_summary_stats, init_db
from app.games.timeline.schema import (
    ClaimCheck,
    TimelineBlindSolveResult,
    TimelineFactCheckResult,
    TimelineSpec,
)
from app.llm.base import LLMProvider, LLMResult, SchemaT
from app.main import app, get_app_settings, get_provider
from app.pipeline.models import InsufficientSourceError, InterestProfile, PipelineError
from app.pipeline.orchestrator import run_generation_pipeline
from tests.test_timeline_validator import make_sources, make_valid_spec


class ScriptedLLM(LLMProvider):
    """Deterministic fake LLM that replays queued responses and records prompts."""

    name = "scripted-fake"

    def __init__(self, responses: list[object]) -> None:
        self._queue = deque(responses)
        self.calls: list[dict[str, object]] = []

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[SchemaT],
        model: str,
        temperature: float = 0.2,
    ) -> LLMResult[SchemaT]:
        self.calls.append(
            {
                "schema": response_schema.__name__,
                "user_prompt": user_prompt,
                "model": model,
            }
        )
        raw = None
        for idx, item in enumerate(self._queue):
            if isinstance(item, response_schema):
                raw = item
                del self._queue[idx]
                break
        if raw is None:
            raw = self._queue.popleft()
        data = raw if isinstance(raw, response_schema) else response_schema.model_validate(raw)
        return LLMResult(
            data=data,
            tokens_in=100,
            tokens_out=50,
            latency_ms=10,
            model=model,
            provider=self.name,
        )


def make_test_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "data_dir": tmp_path,
        "database_path": tmp_path / "pipeline.sqlite3",
        "log_file_path": tmp_path / "pipeline.log",
        "max_retries": 2,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def make_profile() -> InterestProfile:
    return InterestProfile(
        topic="Space Race",
        subtopics=["Satellites", "Human spaceflight", "Moon landing"],
        difficulty="medium",
        search_queries=["Space Race"],
    )


def make_pass_fact_check(spec: TimelineSpec) -> TimelineFactCheckResult:
    return TimelineFactCheckResult(
        checks=[
            ClaimCheck(event_id=e.id, supported_by_source=True, year_matches_source=True, reason="Matches source.")
            for e in spec.events
        ],
        overall_pass=True,
    )


def test_pipeline_happy_path_and_telemetry(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)
    init_db(settings.database_path)
    valid = make_valid_spec()
    llm = ScriptedLLM(
        [
            make_profile(),
            valid,
            make_pass_fact_check(valid),
            TimelineBlindSolveResult(ordered_event_ids=["e1", "e2", "e3", "e4", "e5"]),
        ]
    )

    result = run_generation_pipeline(
        "Space Race",
        settings=settings,
        llm=llm,
        retriever=lambda _profile: make_sources(),
        client_ip_hash="hash-1",
        forced_format="timeline",
    )

    assert result.game_format == "timeline"
    assert result.attempt_count == 1
    assert result.usage.tokens_in == 400
    assert "year" not in result.public_spec["events"][0]
    assert len(result.sources) == 2

    stats = get_summary_stats(settings.database_path)
    assert stats["games_created"] == 1
    assert stats["generation_runs"] == 1


def test_pipeline_retries_with_feedback_on_rule_failure(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)
    init_db(settings.database_path)

    bad_spec = make_valid_spec()
    bad_spec.events[0].label = "Sputnik 1 launched in 1957"  # Year leak!
    good_spec = make_valid_spec()

    llm = ScriptedLLM(
        [
            make_profile(),
            bad_spec,  # Attempt 1 fails deterministic rules (no verifier call wasted!)
            good_spec,  # Attempt 2 succeeds
            make_pass_fact_check(good_spec),
            TimelineBlindSolveResult(ordered_event_ids=["e1", "e2", "e3", "e4", "e5"]),
        ]
    )

    result = run_generation_pipeline(
        "Space Race",
        settings=settings,
        llm=llm,
        retriever=lambda _profile: make_sources(),
        forced_format="timeline",
    )

    assert result.attempt_count == 2
    # Confirm feedback from attempt 1 was injected into attempt 2's prompt
    second_gen_prompt = str(llm.calls[2]["user_prompt"])
    assert "PREVIOUS ATTEMPT FAILED VERIFICATION" in second_gen_prompt
    assert "1957" in second_gen_prompt
    # Confirm verifier wasn't even called on attempt 1
    call_schemas = [c["schema"] for c in llm.calls]
    assert call_schemas == [
        "InterestProfile",
        "TimelineSpec",
        "TimelineSpec",
        "TimelineFactCheckResult",
        "TimelineBlindSolveResult",
    ]


def test_pipeline_stops_after_max_retries(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path, max_retries=1)
    init_db(settings.database_path)

    bad_spec = make_valid_spec()
    bad_spec.events[0].label = "Sputnik 1 launched in 1957"

    llm = ScriptedLLM([make_profile(), bad_spec, bad_spec])
    with pytest.raises(PipelineError):
        run_generation_pipeline(
            "Space Race",
            settings=settings,
            llm=llm,
            retriever=lambda _profile: make_sources(),
            forced_format="timeline",
        )
    assert get_summary_stats(settings.database_path)["games_created"] == 0
    assert get_summary_stats(settings.database_path)["generation_runs"] == 1


def test_pipeline_insufficient_source_skips_generation(tmp_path: Path) -> None:
    settings = make_test_settings(tmp_path)
    init_db(settings.database_path)
    llm = ScriptedLLM([make_profile()])

    def empty_retriever(_profile: InterestProfile):
        raise InsufficientSourceError("Not enough Wikipedia text.")

    with pytest.raises(InsufficientSourceError):
        run_generation_pipeline("xyzzy999", settings=settings, llm=llm, retriever=empty_retriever)
    assert len(llm.calls) == 1  # Only profiler ran


def test_api_full_flow_create_fetch_submit_rate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = make_test_settings(tmp_path)
    init_db(settings.database_path)
    valid = make_valid_spec()
    llm = ScriptedLLM(
        [
            make_profile(),
            valid,
            make_pass_fact_check(valid),
            TimelineBlindSolveResult(ordered_event_ids=["e1", "e2", "e3", "e4", "e5"]),
        ]
    )

    monkeypatch.setattr("app.pipeline.orchestrator.retrieve_wikipedia_sources", lambda _p: make_sources())
    monkeypatch.setattr("app.pipeline.orchestrator.choose_format", lambda *_a, **_kw: "timeline")
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.dependency_overrides[get_provider] = lambda: llm

    try:
        with TestClient(app) as client:
            created = client.post("/api/games", json={"interest": "Space Race"})
            assert created.status_code == 200
            game_id = created.json()["game_id"]
            assert "year" not in created.json()["public_spec"]["events"][0]

            fetched = client.get(f"/api/games/{game_id}")
            assert fetched.status_code == 200
            assert fetched.json()["format"] == "timeline"

            scored = client.post(
                f"/api/games/{game_id}/submit",
                json={"ordered_event_ids": ["e1", "e2", "e3", "e4", "e5"]},
            )
            assert scored.status_code == 200
            assert scored.json()["score"] == 5
            assert scored.json()["max_score"] == 5
            assert scored.json()["correct_order"][0]["date_display"] == "1957"

            rated = client.post(f"/api/games/{game_id}/rate", json={"rating": 5})
            assert rated.status_code == 200

            stats = client.get("/api/stats").json()
            assert stats == {
                "games_created": 1,
                "generation_runs": 1,
                "completions": 1,
                "ratings_count": 1,
                "avg_rating": 5.0,
            }

            home = client.get("/")
            assert home.status_code == 200
            assert "Make a game" in home.text

            share_page = client.get(f"/g/{game_id}")
            assert share_page.status_code == 200
            assert "/static/screens/timeline.js" in share_page.text
            assert "/static/screens/grouping.js" in share_page.text
            assert "/static/screens/clues.js" in share_page.text

            asset = client.get("/static/styles.css")
            assert asset.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_api_check_endpoint_for_grouping_and_clues(tmp_path: Path) -> None:
    from app.db import save_game
    from tests.test_clues_validator import make_valid_clues
    from tests.test_grouping_validator import make_valid_grouping

    settings = make_test_settings(tmp_path)
    init_db(settings.database_path)
    grouping = make_valid_grouping()
    clues = make_valid_clues()
    clues.clues[1].text = "Born in 1815 in England."

    save_game(
        settings.database_path,
        game_id="grp1",
        interest="Space",
        profile={"topic": "Space", "subtopics": ["Planets"], "difficulty": "medium"},
        game_format="grouping",
        planner_mode="planner",
        prompt_version="grouping-v1",
        spec=grouping.model_dump(),
        sources=[{"title": "Solar System", "url": "https://en.wikipedia.org/wiki/Solar_System"}],
    )
    save_game(
        settings.database_path,
        game_id="clu1",
        interest="Ada Lovelace",
        profile={"topic": "Ada Lovelace", "subtopics": ["Computing"], "difficulty": "medium"},
        game_format="clues",
        planner_mode="planner",
        prompt_version="clues-v1",
        spec=clues.model_dump(),
        sources=[{"title": "Ada Lovelace", "url": "https://en.wikipedia.org/wiki/Ada_Lovelace"}],
    )

    app.dependency_overrides[get_app_settings] = lambda: settings
    try:
        with TestClient(app) as client:
            grp_miss = client.post("/api/games/grp1/check", json={"items": ["Mercury", "Venus", "Earth", "Jupiter"]})
            assert grp_miss.status_code == 200
            assert grp_miss.json() == {"correct": False, "is_one_away": True}

            grp_hit = client.post("/api/games/grp1/check", json={"items": ["Mercury", "Venus", "Earth", "Mars"]})
            assert grp_hit.status_code == 200
            assert grp_hit.json()["correct"] is True

            clue_miss = client.post("/api/games/clu1/check", json={"guess": "Alan Turing"})
            assert clue_miss.status_code == 200
            assert clue_miss.json() == {"correct": False}

            clue_hit = client.post("/api/games/clu1/check", json={"guess": "Lovelace"})
            assert clue_hit.status_code == 200
            assert clue_hit.json() == {"correct": True}
    finally:
        app.dependency_overrides.clear()
