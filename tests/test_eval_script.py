"""Unit tests for the 20-interest batch evaluation script and CSV export."""

from __future__ import annotations

import csv
from pathlib import Path

from app.config import Settings
from app.games.timeline.schema import TimelineBlindSolveResult
from scripts.eval_batch import DEFAULT_INTERESTS_PATH, CSV_COLUMNS, load_interests, run_batch
from tests.test_pipeline import ScriptedLLM, make_pass_fact_check, make_profile
from tests.test_timeline_validator import make_sources, make_valid_spec


def test_fixed_interests_file_has_20_entries() -> None:
    interests = load_interests(DEFAULT_INTERESTS_PATH)
    assert len(interests) == 20
    assert len(set(i.lower() for i in interests)) == 20


def test_eval_batch_exports_csv_with_blank_human_labels(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        database_path=tmp_path / "eval.sqlite3",
        log_file_path=tmp_path / "eval.log",
    )
    valid = make_valid_spec()
    llm = ScriptedLLM(
        [
            make_profile(),
            valid,
            make_pass_fact_check(valid),
            TimelineBlindSolveResult(ordered_event_ids=["e1", "e2", "e3", "e4", "e5"]),
        ]
    )
    out_csv = tmp_path / "eval.csv"

    # Use monkeypatch-free forced path by checking planner chooses valid timeline if rich dated source
    dated_sources = make_sources()
    dated_sources[0].extract = (
        "1957 Sputnik 1 launched in 1957. 1958 Explorer. 1961 Yuri Gagarin orbited Earth in 1961. "
        "1962 Friendship. 1965 spacewalk. 1968 Apollo 8. 1969 Apollo 11 landed on the Moon in 1969. "
        "1971 Salyut. 1973 Skylab. 1975 Apollo-Soyuz. 1981 Columbia flew in 1981. 1986 Challenger. "
        "1990 Hubble. 1998 ISS. 2011 Program ended in 2011."
    )

    rows = run_batch(
        ["Space Race"],
        modes=["planner"],
        output_path=out_csv,
        settings=settings,
        llm=llm,
        retriever=lambda _p: dated_sources,
    )
    assert len(rows) == 1
    assert rows[0]["status"] == "ok"
    assert rows[0]["format"] == "timeline"

    with out_csv.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == CSV_COLUMNS
        exported = list(reader)

    assert len(exported) == 1
    assert exported[0]["interest"] == "Space Race"
    assert "1957: Sputnik 1 launches" in exported[0]["game_summary_for_review"]
    # Human labeling columns intentionally start blank
    assert exported[0]["human_factual_ok"] == ""
    assert exported[0]["human_fun_1_5"] == ""
