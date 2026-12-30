"""SQLite persistence for games, generation telemetry, and player events.

Using SQLite in WAL mode gives us concurrent reads during writes, zero extra
infrastructure, and simple persistence on a Render Starter persistent disk.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY,
    interest TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    format TEXT NOT NULL,
    planner_mode TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    sources_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS generation_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT REFERENCES games(id) ON DELETE SET NULL,
    interest TEXT NOT NULL,
    format TEXT,
    planner_mode TEXT NOT NULL,
    prompt_version TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    validation_result TEXT NOT NULL,
    failure_reasons_json TEXT NOT NULL DEFAULT '[]',
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_message TEXT,
    client_ip_hash TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS play_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL CHECK(event_type IN ('start', 'complete', 'rate')),
    score REAL,
    max_score REAL,
    rating INTEGER CHECK(rating IS NULL OR (rating >= 1 AND rating <= 5)),
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_runs_created_at ON generation_runs(created_at);
CREATE INDEX IF NOT EXISTS idx_runs_ip_created ON generation_runs(client_ip_hash, created_at);
CREATE INDEX IF NOT EXISTS idx_play_events_game ON play_events(game_id);
"""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format (lexicographically sortable)."""
    return datetime.now(timezone.utc).isoformat()


def init_db(db_path: Path) -> None:
    """Create parent directory, enable WAL mode, and ensure tables exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection with automatic commit/rollback."""
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def save_game(
    db_path: Path,
    *,
    game_id: str,
    interest: str,
    profile: dict[str, Any],
    game_format: str,
    planner_mode: str,
    prompt_version: str,
    spec: dict[str, Any],
    sources: list[dict[str, Any]],
) -> None:
    """Persist a verified game spec (including answers for server-side scoring)."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO games (
                id, interest, profile_json, format, planner_mode,
                prompt_version, spec_json, sources_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                game_id,
                interest,
                json.dumps(profile, ensure_ascii=False),
                game_format,
                planner_mode,
                prompt_version,
                json.dumps(spec, ensure_ascii=False),
                json.dumps(sources, ensure_ascii=False),
                utc_now_iso(),
            ),
        )


def get_game(db_path: Path, game_id: str) -> dict[str, Any] | None:
    """Fetch a stored game by ID, decoding JSON columns."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "interest": row["interest"],
        "profile": json.loads(row["profile_json"]),
        "format": row["format"],
        "planner_mode": row["planner_mode"],
        "prompt_version": row["prompt_version"],
        "spec": json.loads(row["spec_json"]),
        "sources": json.loads(row["sources_json"]),
        "created_at": row["created_at"],
    }


def log_generation_run(
    db_path: Path,
    *,
    game_id: str | None,
    interest: str,
    game_format: str | None,
    planner_mode: str,
    prompt_version: str | None,
    attempt_count: int,
    validation_result: str,
    failure_reasons: list[str] | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    latency_ms: int = 0,
    status: str,
    error_message: str | None = None,
    client_ip_hash: str | None = None,
    created_at: str | None = None,
) -> int:
    """Record telemetry for one generation attempt/pipeline run."""
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO generation_runs (
                game_id, interest, format, planner_mode, prompt_version,
                attempt_count, validation_result, failure_reasons_json,
                tokens_in, tokens_out, latency_ms, status, error_message,
                client_ip_hash, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                game_id,
                interest,
                game_format,
                planner_mode,
                prompt_version,
                attempt_count,
                validation_result,
                json.dumps(failure_reasons or [], ensure_ascii=False),
                tokens_in,
                tokens_out,
                latency_ms,
                status,
                error_message,
                client_ip_hash,
                created_at or utc_now_iso(),
            ),
        )
        return int(cursor.lastrowid)


def log_play_event(
    db_path: Path,
    *,
    game_id: str,
    event_type: str,
    score: float | None = None,
    max_score: float | None = None,
    rating: int | None = None,
    details: dict[str, Any] | None = None,
) -> int:
    """Record a player start, completion (with score), or 1-5 fun rating."""
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO play_events (
                game_id, event_type, score, max_score, rating, details_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                game_id,
                event_type,
                score,
                max_score,
                rating,
                json.dumps(details or {}, ensure_ascii=False),
                utc_now_iso(),
            ),
        )
        return int(cursor.lastrowid)


def count_runs_since(
    db_path: Path,
    *,
    since_iso: str,
    client_ip_hash: str | None = None,
) -> int:
    """Count generation runs since a UTC ISO timestamp (optionally per IP hash)."""
    with get_connection(db_path) as conn:
        if client_ip_hash is not None:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM generation_runs
                WHERE client_ip_hash = ? AND created_at >= ?
                """,
                (client_ip_hash, since_iso),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM generation_runs WHERE created_at >= ?",
                (since_iso,),
            ).fetchone()
    return int(row["cnt"])


def get_summary_stats(db_path: Path) -> dict[str, Any]:
    """Return real aggregate metrics from SQLite (never fabricated)."""
    with get_connection(db_path) as conn:
        games_count = conn.execute("SELECT COUNT(*) AS c FROM games").fetchone()["c"]
        runs_count = conn.execute("SELECT COUNT(*) AS c FROM generation_runs").fetchone()["c"]
        completions_count = conn.execute(
            "SELECT COUNT(*) AS c FROM play_events WHERE event_type = 'complete'"
        ).fetchone()["c"]
        rating_row = conn.execute(
            "SELECT COUNT(*) AS c, AVG(rating) AS avg_rating FROM play_events WHERE event_type = 'rate'"
        ).fetchone()
    return {
        "games_created": int(games_count),
        "generation_runs": int(runs_count),
        "completions": int(completions_count),
        "ratings_count": int(rating_row["c"]),
        "avg_rating": round(float(rating_row["avg_rating"]), 2)
        if rating_row["avg_rating"] is not None
        else None,
    }
