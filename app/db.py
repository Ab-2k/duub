"""Database persistence for games, generation telemetry, and player events.

Supports two zero-cost SQLite backends behind the exact same functions:
1. Local SQLite file (WAL mode) — default for local development and pytest.
2. Turso (hosted SQLite via HTTPS /v2/pipeline) — enabled automatically when
   TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are set (ideal for Render Free,
   which has no persistent disk).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

import httpx

logger = logging.getLogger(__name__)

SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS games (
        id TEXT PRIMARY KEY,
        interest TEXT NOT NULL,
        profile_json TEXT NOT NULL,
        format TEXT NOT NULL,
        planner_mode TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        spec_json TEXT NOT NULL,
        sources_json TEXT NOT NULL,
        visitor_id TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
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
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS play_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
        event_type TEXT NOT NULL CHECK(event_type IN ('start', 'complete', 'rate')),
        score REAL,
        max_score REAL,
        rating INTEGER CHECK(rating IS NULL OR (rating >= 1 AND rating <= 5)),
        details_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_runs_created_at ON generation_runs(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_runs_ip_created ON generation_runs(client_ip_hash, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_play_events_game ON play_events(game_id)",
]

VISITOR_INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS idx_games_visitor_interest "
    "ON games(visitor_id, interest, created_at)"
)

SCHEMA_SQL = ";\n".join(SCHEMA_STATEMENTS) + ";"


def _normalize_turso_url(raw_url: str) -> str:
    """Convert libsql:// or https:// Turso URL into the /v2/pipeline HTTP endpoint."""
    url = raw_url.strip().rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    elif url.startswith("wss://"):
        url = "https://" + url[len("wss://"):]
    if not url.endswith("/v2/pipeline"):
        url = f"{url}/v2/pipeline"
    return url


def _encode_turso_arg(value: Any) -> dict[str, Any]:
    """Encode a Python value into Turso Hrana HTTP v2 typed JSON argument."""
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    return {"type": "text", "value": str(value)}


def _decode_turso_cell(cell: dict[str, Any]) -> Any:
    """Decode a Turso Hrana HTTP v2 cell value back into a Python object."""
    cell_type = cell.get("type")
    if cell_type == "null":
        return None
    if cell_type == "integer":
        return int(cell["value"])
    if cell_type == "float":
        return float(cell["value"])
    return cell.get("value")


class TursoClient:
    """Minimal HTTPS client for Turso's /v2/pipeline API using httpx (zero extra deps)."""

    def __init__(self, database_url: str, auth_token: str, timeout: float = 10.0) -> None:
        self.endpoint = _normalize_turso_url(database_url)
        self.auth_token = auth_token
        self.timeout = timeout

    def execute_batch(
        self,
        statements: Sequence[tuple[str, Sequence[Any] | None]],
    ) -> list[dict[str, Any]]:
        requests_payload: list[dict[str, Any]] = []
        for sql, params in statements:
            stmt: dict[str, Any] = {"sql": sql}
            if params:
                stmt["args"] = [_encode_turso_arg(v) for v in params]
            requests_payload.append({"type": "execute", "stmt": stmt})
        requests_payload.append({"type": "close"})

        headers = {
            "Authorization": f"Bearer {self.auth_token}",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(self.endpoint, json={"requests": requests_payload}, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        results = data.get("results", [])
        parsed_results: list[dict[str, Any]] = []
        for item in results[: len(statements)]:
            if item.get("type") == "error":
                msg = item.get("error", {}).get("message", str(item))
                raise RuntimeError(f"Turso SQL error: {msg}")
            res = item.get("response", {}).get("result", {})
            cols = [c.get("name") for c in res.get("cols", [])]
            rows = [
                {cols[idx]: _decode_turso_cell(cell) for idx, cell in enumerate(row)}
                for row in res.get("rows", [])
            ]
            last_rowid = res.get("last_insert_rowid")
            parsed_results.append(
                {
                    "rows": rows,
                    "last_insert_rowid": int(last_rowid) if last_rowid is not None else None,
                }
            )
        return parsed_results

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any]:
        return self.execute_batch([(sql, params)])[0]


_active_turso: TursoClient | None = None


def configure_turso(database_url: str, auth_token: str) -> None:
    """Enable Turso remote SQLite when both URL and auth token are provided."""
    global _active_turso  # noqa: PLW0603
    if database_url and auth_token:
        _active_turso = TursoClient(database_url, auth_token)
        logger.info("db_backend=turso endpoint=%s", _active_turso.endpoint)
    else:
        _active_turso = None


def active_backend_name() -> str:
    return "turso" if _active_turso is not None else "sqlite"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_visitor_column_turso(client: TursoClient) -> None:
    """Safely migrate existing Turso `games` tables missing `visitor_id`."""
    info = client.execute("PRAGMA table_info(games)")
    cols = {row.get("name") for row in info["rows"]}
    if "visitor_id" not in cols:
        client.execute("ALTER TABLE games ADD COLUMN visitor_id TEXT")
    client.execute(VISITOR_INDEX_SQL)


def init_db(db_path: Path) -> None:
    if _active_turso is not None:
        _active_turso.execute_batch([(sql, None) for sql in SCHEMA_STATEMENTS])
        _ensure_visitor_column_turso(_active_turso)
        return
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(games)").fetchall()}
        if "visitor_id" not in cols:
            conn.execute("ALTER TABLE games ADD COLUMN visitor_id TEXT")
        conn.execute(VISITOR_INDEX_SQL)


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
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


def _execute_write(db_path: Path, sql: str, params: Sequence[Any]) -> int:
    if _active_turso is not None:
        res = _active_turso.execute(sql, params)
        return int(res["last_insert_rowid"] or 0)
    with get_connection(db_path) as conn:
        cursor = conn.execute(sql, tuple(params))
        return int(cursor.lastrowid or 0)


def _fetch_one(db_path: Path, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
    if _active_turso is not None:
        rows = _active_turso.execute(sql, params)["rows"]
        return rows[0] if rows else None
    with get_connection(db_path) as conn:
        row = conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row is not None else None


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
    visitor_id: str | None = None,
) -> None:
    sql = """
        INSERT INTO games (
            id, interest, profile_json, format, planner_mode,
            prompt_version, spec_json, sources_json, visitor_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    params = (
        game_id,
        interest,
        json.dumps(profile, ensure_ascii=False),
        game_format,
        planner_mode,
        prompt_version,
        json.dumps(spec, ensure_ascii=False),
        json.dumps(sources, ensure_ascii=False),
        visitor_id,
        utc_now_iso(),
    )
    _execute_write(db_path, sql, params)


def _fetch_all(db_path: Path, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    if _active_turso is not None:
        return _active_turso.execute(sql, params)["rows"]
    with get_connection(db_path) as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]


def get_recent_games_for_interest(
    db_path: Path,
    interest: str,
    *,
    visitor_id: str | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Return recent format & answer metadata scoped strictly to one anonymous visitor.

    If no visitor_id is present, return an empty list so one visitor's history
    never leaks into another visitor's format choice or avoid-answer list.
    """
    if not visitor_id:
        return []
    norm_interest = " ".join(interest.strip().lower().split())
    rows = _fetch_all(
        db_path,
        """
        SELECT format, spec_json, created_at
        FROM games
        WHERE visitor_id = ? AND LOWER(TRIM(interest)) = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (visitor_id, norm_interest, limit),
    )
    results: list[dict[str, Any]] = []
    for row in rows:
        spec = json.loads(row["spec_json"]) if row.get("spec_json") else {}
        results.append(
            {
                "format": row["format"],
                "title": spec.get("title"),
                "answer": spec.get("answer"),
                "created_at": row["created_at"],
            }
        )
    return results


def get_game(db_path: Path, game_id: str) -> dict[str, Any] | None:
    row = _fetch_one(db_path, "SELECT * FROM games WHERE id = ?", (game_id,))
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
    sql = """
        INSERT INTO generation_runs (
            game_id, interest, format, planner_mode, prompt_version,
            attempt_count, validation_result, failure_reasons_json,
            tokens_in, tokens_out, latency_ms, status, error_message,
            client_ip_hash, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    params = (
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
    )
    return _execute_write(db_path, sql, params)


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
    sql = """
        INSERT INTO play_events (
            game_id, event_type, score, max_score, rating, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
    """
    params = (
        game_id,
        event_type,
        score,
        max_score,
        rating,
        json.dumps(details or {}, ensure_ascii=False),
        utc_now_iso(),
    )
    return _execute_write(db_path, sql, params)


def count_runs_since(
    db_path: Path,
    *,
    since_iso: str,
    client_ip_hash: str | None = None,
) -> int:
    if client_ip_hash is not None:
        row = _fetch_one(
            db_path,
            "SELECT COUNT(*) AS cnt FROM generation_runs WHERE client_ip_hash = ? AND created_at >= ?",
            (client_ip_hash, since_iso),
        )
    else:
        row = _fetch_one(
            db_path,
            "SELECT COUNT(*) AS cnt FROM generation_runs WHERE created_at >= ?",
            (since_iso,),
        )
    return int(row["cnt"]) if row else 0


def get_summary_stats(db_path: Path) -> dict[str, Any]:
    if _active_turso is not None:
        res = _active_turso.execute_batch(
            [
                ("SELECT COUNT(*) AS c FROM games", None),
                ("SELECT COUNT(*) AS c FROM generation_runs", None),
                ("SELECT COUNT(*) AS c FROM play_events WHERE event_type = 'complete'", None),
                ("SELECT COUNT(*) AS c, AVG(rating) AS avg_rating FROM play_events WHERE event_type = 'rate'", None),
            ]
        )
        games_count = res[0]["rows"][0]["c"]
        runs_count = res[1]["rows"][0]["c"]
        completions_count = res[2]["rows"][0]["c"]
        rating_row = res[3]["rows"][0]
    else:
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
