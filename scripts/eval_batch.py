"""Batch evaluation runner: executes 20 fixed interests and exports CSV for hand-labeling.

Usage examples:
  # Run all 20 interests with the heuristic planner
  .venv\\Scripts\\python.exe -m scripts.eval_batch --mode planner

  # Run both planner and random mode (40 runs) for A/B comparison
  .venv\\Scripts\\python.exe -m scripts.eval_batch --mode both --seed 42

  # Quick 2-interest smoke test
  .venv\\Scripts\\python.exe -m scripts.eval_batch --mode planner --limit 2

  # Inspect the plan without spending API tokens
  .venv\\Scripts\\python.exe -m scripts.eval_batch --mode both --dry-run
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings
from app.db import configure_turso, get_game, init_db
from app.llm.base import LLMProvider
from app.llm.factory import get_llm_provider
from app.pipeline.models import InsufficientSourceError, PipelineError
from app.pipeline.orchestrator import RetrieverFn, run_generation_pipeline

try:
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

DEFAULT_INTERESTS_PATH = Path(__file__).resolve().parent / "interests.txt"

CSV_COLUMNS = [
    "interest",
    "planner_mode",
    "status",
    "game_id",
    "format",
    "prompt_version",
    "attempt_count",
    "validation_result",
    "failure_reasons",
    "tokens_in",
    "tokens_out",
    "latency_ms",
    "title",
    "sources",
    "game_summary_for_review",
    "raw_spec_json",
    # Blank columns for manual hand-labeling
    "human_factual_ok",
    "human_solvable_fair",
    "human_format_fit",
    "human_fun_1_5",
    "human_notes",
]


def load_interests(path: Path) -> list[str]:
    """Read non-empty, non-comment lines from the interests file."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def format_spec_for_human_review(game_format: str | None, spec: dict[str, Any] | None) -> str:
    """Flatten a generated spec into compact readable text for fast spreadsheet labeling."""
    if not spec or not game_format:
        return ""
    if game_format == "timeline":
        events = sorted(spec.get("events", []), key=lambda e: e.get("year", 0))
        return " | ".join(f"{e.get('date_display', '?')}: {e.get('label', '')}" for e in events)
    if game_format == "grouping":
        groups = sorted(spec.get("groups", []), key=lambda g: g.get("difficulty", 0))
        return " | ".join(
            f"[L{g.get('difficulty')}] {g.get('name')}: {', '.join(g.get('items', []))}"
            for g in groups
        )
    if game_format == "clues":
        clues = sorted(spec.get("clues", []), key=lambda c: c.get("order", 0))
        clues_text = " ; ".join(f"({c.get('order')}) {c.get('text')}" for c in clues)
        return f"ANSWER={spec.get('answer')} || {clues_text}"
    return json.dumps(spec, ensure_ascii=False)


def run_batch(
    interests: list[str],
    *,
    modes: list[str],
    output_path: Path,
    settings: Settings,
    llm: LLMProvider,
    retriever: RetrieverFn | None = None,
) -> list[dict[str, Any]]:
    """Run each interest across the requested modes and export results to CSV."""
    init_db(settings.database_path)
    rows: list[dict[str, Any]] = []

    for mode in modes:
        for idx, interest in enumerate(interests, start=1):
            print(f"[{mode}] ({idx}/{len(interests)}) Running: {interest}")
            row: dict[str, Any] = {col: "" for col in CSV_COLUMNS}
            row["interest"] = interest
            row["planner_mode"] = mode

            try:
                result = run_generation_pipeline(
                    interest,
                    settings=settings,
                    llm=llm,
                    retriever=retriever,
                    planner_mode=mode,
                    use_recent_history=False,
                )
                stored = get_game(settings.database_path, result.game_id)
                spec = stored["spec"] if stored else {}

                row.update(
                    {
                        "status": "ok",
                        "game_id": result.game_id,
                        "format": result.game_format,
                        "prompt_version": result.prompt_version,
                        "attempt_count": result.attempt_count,
                        "validation_result": "passed" if result.attempt_count == 1 else "passed_after_retry",
                        "tokens_in": result.usage.tokens_in,
                        "tokens_out": result.usage.tokens_out,
                        "latency_ms": result.usage.latency_ms,
                        "title": result.title,
                        "sources": "; ".join(f"{s.title} ({s.url})" for s in result.sources),
                        "game_summary_for_review": format_spec_for_human_review(result.game_format, spec),
                        "raw_spec_json": json.dumps(spec, ensure_ascii=False),
                    }
                )
            except InsufficientSourceError as exc:
                row.update(
                    {
                        "status": "insufficient_source",
                        "validation_result": "insufficient_source",
                        "failure_reasons": str(exc),
                    }
                )
            except PipelineError as exc:
                row.update(
                    {
                        "status": "failed",
                        "validation_result": "failed",
                        "failure_reasons": str(exc),
                    }
                )
            rows.append(row)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    return rows


def print_summary(rows: list[dict[str, Any]], output_path: Path) -> None:
    """Print strictly measured counts from this batch (never fabricated metrics)."""
    total = len(rows)
    ok_rows = [r for r in rows if r["status"] == "ok"]
    insufficient = sum(1 for r in rows if r["status"] == "insufficient_source")
    failed = sum(1 for r in rows if r["status"] == "failed")

    avg_tokens_in = round(sum(int(r["tokens_in"] or 0) for r in ok_rows) / len(ok_rows), 1) if ok_rows else 0.0
    avg_tokens_out = round(sum(int(r["tokens_out"] or 0) for r in ok_rows) / len(ok_rows), 1) if ok_rows else 0.0
    avg_latency_ms = round(sum(int(r["latency_ms"] or 0) for r in ok_rows) / len(ok_rows), 1) if ok_rows else 0.0

    by_format: dict[str, int] = {}
    for r in ok_rows:
        fmt = str(r["format"] or "unknown")
        by_format[fmt] = by_format.get(fmt, 0) + 1

    print("\n--- Evaluation Batch Summary (measured) ---")
    print(f"Total runs:          {total}")
    print(f"Succeeded:           {len(ok_rows)}")
    print(f"Insufficient source: {insufficient}")
    print(f"Failed:              {failed}")
    print(f"Formats generated:   {by_format}")
    print(f"Avg tokens (ok):     in={avg_tokens_in}, out={avg_tokens_out}")
    print(f"Avg latency ms (ok): {avg_latency_ms}")
    print(f"CSV exported to:     {output_path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run fixed interests and export games to CSV for hand-labeling.")
    parser.add_argument("--mode", choices=["planner", "random", "both"], default="planner")
    parser.add_argument("--interests", type=Path, default=DEFAULT_INTERESTS_PATH)
    parser.add_argument("--limit", type=int, default=0, help="Run only the first N interests (0 = all).")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true", help="Print the run plan without calling any API.")
    args = parser.parse_args(argv)

    interests = load_interests(args.interests)
    if args.limit > 0:
        interests = interests[: args.limit]
    modes = ["planner", "random"] if args.mode == "both" else [args.mode]

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    output_path = args.output or Path(f"eval_output_{args.mode}_{timestamp}.csv")

    if args.dry_run:
        print(f"Dry run: {len(interests)} interests x {modes} = {len(interests) * len(modes)} runs -> {output_path}")
        for item in interests:
            print(f"  - {item}")
        return 0

    settings = get_settings()
    configure_turso(settings.turso_database_url, settings.turso_auth_token)
    llm = get_llm_provider(settings)
    rows = run_batch(interests, modes=modes, output_path=output_path, settings=settings, llm=llm)
    print_summary(rows, output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
