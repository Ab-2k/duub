"""Tests for per-visitor history isolation and backward-compatible SQLite migration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import get_recent_games_for_interest, init_db, save_game
from app.games.timeline.schema import TimelineBlindSolveResult
from app.main import VISITOR_COOKIE_NAME, app, get_app_settings, get_provider
from tests.test_pipeline import ScriptedLLM, make_pass_fact_check, make_profile
from tests.test_timeline_validator import make_sources, make_valid_spec


def test_visitor_history_is_strictly_isolated(tmp_path: Path) -> None:
    db_path = tmp_path / "iso.sqlite3"
    init_db(db_path)

    save_game(
        db_path,
        game_id="gA1",
        interest="FC Barcelona",
        profile={"topic": "FC Barcelona"},
        game_format="clues",
        planner_mode="planner",
        prompt_version="clues-v2",
        spec={"answer": "Joan Gamper", "title": "Mystery Founder"},
        sources=[],
        visitor_id="visitor-a",
    )

    a_hist = get_recent_games_for_interest(db_path, "  fc barcelona ", visitor_id="visitor-a")
    assert len(a_hist) == 1
    assert a_hist[0]["format"] == "clues"
    assert a_hist[0]["answer"] == "Joan Gamper"

    # Visitor B is completely unaffected by Visitor A
    assert get_recent_games_for_interest(db_path, "FC Barcelona", visitor_id="visitor-b") == []
    # Missing visitor_id never leaks global history
    assert get_recent_games_for_interest(db_path, "FC Barcelona", visitor_id=None) == []


def test_init_db_migrates_legacy_games_table_without_visitor_id(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE games (
            id TEXT PRIMARY KEY,
            interest TEXT NOT NULL,
            profile_json TEXT NOT NULL,
            format TEXT NOT NULL,
            planner_mode TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            spec_json TEXT NOT NULL,
            sources_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO games VALUES ('old1', 'Space Race', '{}', 'timeline', 'planner', 'timeline-v1', '{}', '[]', '2026-01-01T00:00:00Z')"
    )
    conn.commit()
    conn.close()

    init_db(db_path)
    conn = sqlite3.connect(str(db_path))
    cols = {row[1] for row in conn.execute("PRAGMA table_info(games)").fetchall()}
    existing_count = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    conn.close()

    assert "visitor_id" in cols
    assert existing_count == 1


def test_api_sets_httponly_visitor_cookie(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(
        data_dir=tmp_path,
        database_path=tmp_path / "cookie.sqlite3",
        log_file_path=tmp_path / "cookie.log",
    )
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
            resp = client.post("/api/games", json={"interest": "Space Race"})
            assert resp.status_code == 200
            assert VISITOR_COOKIE_NAME in resp.cookies
            set_cookie = resp.headers.get("set-cookie", "").lower()
            assert "httponly" in set_cookie
            assert "samesite=lax" in set_cookie
    finally:
        app.dependency_overrides.clear()
