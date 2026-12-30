"""Tests for Milestone 1: SQLite persistence, rate limiter, and LLM contract."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Type

import pytest
from pydantic import BaseModel

from app.config import Settings
from app.db import get_game, get_summary_stats, init_db, log_generation_run, log_play_event, save_game
from app.llm.base import LLMError, LLMProvider, LLMResult, SchemaT
from app.llm.factory import get_llm_provider
from app.rate_limit import check_rate_limit, hash_ip


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "data_dir": tmp_path,
        "database_path": tmp_path / "test.sqlite3",
        "log_file_path": tmp_path / "test.log",
        "rate_limit_enabled": True,
        "rate_limit_short_count": 2,
        "rate_limit_short_window_seconds": 600,
        "rate_limit_daily_ip": 3,
        "rate_limit_daily_global": 4,
        "ip_hash_salt": "test-salt",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_db_persistence_and_stats(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    init_db(settings.database_path)

    save_game(
        settings.database_path,
        game_id="abc123",
        interest="Space Race",
        profile={"topic": "Space Race", "subtopics": ["Apollo"], "difficulty": "medium"},
        game_format="timeline",
        planner_mode="planner",
        prompt_version="timeline-v1",
        spec={"events": [{"id": "e1", "label": "Sputnik 1", "year": 1957}]},
        sources=[{"title": "Space Race", "url": "https://en.wikipedia.org/wiki/Space_Race"}],
    )
    loaded = get_game(settings.database_path, "abc123")
    assert loaded is not None
    assert loaded["format"] == "timeline"
    assert loaded["spec"]["events"][0]["year"] == 1957

    log_generation_run(
        settings.database_path,
        game_id="abc123",
        interest="Space Race",
        game_format="timeline",
        planner_mode="planner",
        prompt_version="timeline-v1",
        attempt_count=1,
        validation_result="passed",
        tokens_in=500,
        tokens_out=200,
        latency_ms=850,
        status="ok",
    )
    log_play_event(settings.database_path, game_id="abc123", event_type="complete", score=5, max_score=5)
    log_play_event(settings.database_path, game_id="abc123", event_type="rate", rating=4)

    stats = get_summary_stats(settings.database_path)
    assert stats == {
        "games_created": 1,
        "generation_runs": 1,
        "completions": 1,
        "ratings_count": 1,
        "avg_rating": 4.0,
    }


def test_rate_limit_short_daily_and_global(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    init_db(settings.database_path)

    ip1 = hash_ip("1.2.3.4", settings.ip_hash_salt)
    ip2 = hash_ip("5.6.7.8", settings.ip_hash_salt)
    assert ip1 != ip2
    assert "1.2.3.4" not in ip1

    assert check_rate_limit(settings, ip1).allowed is True

    # Two recent runs hit short window limit (2 per 10 min)
    for _ in range(2):
        log_generation_run(
            settings.database_path,
            game_id=None,
            interest="test",
            game_format="timeline",
            planner_mode="planner",
            prompt_version="v1",
            attempt_count=1,
            validation_result="passed",
            status="ok",
            client_ip_hash=ip1,
        )
    short_blocked = check_rate_limit(settings, ip1)
    assert short_blocked.allowed is False
    assert "10 minutes" in (short_blocked.reason or "")

    # An older run (2 hours ago) pushes ip1 to daily cap (3) without filling short window
    two_hours_ago = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    log_generation_run(
        settings.database_path,
        game_id=None,
        interest="old",
        game_format="timeline",
        planner_mode="planner",
        prompt_version="v1",
        attempt_count=1,
        validation_result="passed",
        status="ok",
        client_ip_hash=ip1,
        created_at=two_hours_ago,
    )
    # Different IP is still allowed until global cap (4) is reached
    assert check_rate_limit(settings, ip2).allowed is True

    log_generation_run(
        settings.database_path,
        game_id=None,
        interest="other",
        game_format="timeline",
        planner_mode="planner",
        prompt_version="v1",
        attempt_count=1,
        validation_result="passed",
        status="ok",
        client_ip_hash=ip2,
    )
    global_blocked = check_rate_limit(settings, ip2)
    assert global_blocked.allowed is False
    assert "daily game generation quota" in (global_blocked.reason or "")

    # Disabled flag bypasses limits cleanly without removing the limiter code
    disabled = make_settings(tmp_path, rate_limit_enabled=False)
    assert check_rate_limit(disabled, ip1).allowed is True
    assert check_rate_limit(disabled, ip2).allowed is True


class DummyOutput(BaseModel):
    answer: str


class FakeProvider(LLMProvider):
    name = "fake"

    def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[SchemaT],
        model: str,
        temperature: float = 0.2,
    ) -> LLMResult[SchemaT]:
        return LLMResult(
            data=response_schema.model_validate({"answer": "ok"}),
            tokens_in=10,
            tokens_out=5,
            latency_ms=1,
            model=model,
            provider=self.name,
        )


def test_swappable_llm_contract(tmp_path: Path) -> None:
    fake = FakeProvider()
    res = fake.generate_json(
        system_prompt="sys",
        user_prompt="usr",
        response_schema=DummyOutput,
        model="fake-1",
    )
    assert res.data.answer == "ok"
    assert res.provider == "fake"

    bad_settings = make_settings(tmp_path, llm_provider="unknown")
    with pytest.raises(LLMError):
        get_llm_provider(bad_settings)
