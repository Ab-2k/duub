"""Unit tests for the Turso HTTP v2/pipeline SQLite adapter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app import db
from app.db import _decode_turso_cell, _encode_turso_arg, _normalize_turso_url


def test_normalize_turso_url() -> None:
    assert (
        _normalize_turso_url("libsql://duub-user.turso.io")
        == "https://duub-user.turso.io/v2/pipeline"
    )
    assert (
        _normalize_turso_url("https://duub-user.turso.io/")
        == "https://duub-user.turso.io/v2/pipeline"
    )


def test_encode_and_decode_turso_types() -> None:
    assert _encode_turso_arg(None) == {"type": "null"}
    assert _encode_turso_arg(42) == {"type": "integer", "value": "42"}
    assert _encode_turso_arg(True) == {"type": "integer", "value": "1"}
    assert _encode_turso_arg(3.5) == {"type": "float", "value": 3.5}
    assert _encode_turso_arg("Space Race") == {"type": "text", "value": "Space Race"}

    assert _decode_turso_cell({"type": "null"}) is None
    assert _decode_turso_cell({"type": "integer", "value": "42"}) == 42
    assert _decode_turso_cell({"type": "float", "value": 3.5}) == 3.5
    assert _decode_turso_cell({"type": "text", "value": "ok"}) == "ok"


def test_turso_backend_routing_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    captured_requests: list[dict[str, Any]] = []

    class FakeResponse:
        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return self._payload

    class FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, url: str, json: dict[str, Any], headers: dict[str, str]) -> FakeResponse:
            assert url == "https://duub.turso.io/v2/pipeline"
            assert headers["Authorization"] == "Bearer test-token"
            captured_requests.append(json)
            req_count = len(json["requests"]) - 1
            if req_count == 4:
                return FakeResponse(
                    {
                        "results": [
                            {"type": "ok", "response": {"result": {"cols": [{"name": "c"}], "rows": [[{"type": "integer", "value": "2"}]]}}},
                            {"type": "ok", "response": {"result": {"cols": [{"name": "c"}], "rows": [[{"type": "integer", "value": "3"}]]}}},
                            {"type": "ok", "response": {"result": {"cols": [{"name": "c"}], "rows": [[{"type": "integer", "value": "1"}]]}}},
                            {
                                "type": "ok",
                                "response": {
                                    "result": {
                                        "cols": [{"name": "c"}, {"name": "avg_rating"}],
                                        "rows": [[{"type": "integer", "value": "1"}, {"type": "float", "value": 4.5}]],
                                    }
                                },
                            },
                            {"type": "ok"},
                        ]
                    }
                )
            return FakeResponse(
                {
                    "results": [
                        {"type": "ok", "response": {"result": {"cols": [], "rows": [], "last_insert_rowid": "7"}}},
                        {"type": "ok"},
                    ]
                }
            )

    monkeypatch.setattr(db.httpx, "Client", FakeClient)
    db.configure_turso("libsql://duub.turso.io", "test-token")
    try:
        assert db.active_backend_name() == "turso"
        stats = db.get_summary_stats(tmp_path / "unused.sqlite3")
        assert stats == {
            "games_created": 2,
            "generation_runs": 3,
            "completions": 1,
            "ratings_count": 1,
            "avg_rating": 4.5,
        }
        event_id = db.log_play_event(tmp_path / "unused.sqlite3", game_id="g1", event_type="rate", rating=5)
        assert event_id == 7
        assert len(captured_requests) == 2
    finally:
        db.configure_turso("", "")
    assert db.active_backend_name() == "sqlite"
