# Duub — Fact-Checked AI Game Engine

Type any interest into one input box and play a freshly generated, Wikipedia-grounded, verified browser game—shareable by link, mobile-friendly, and no login required.

**Formats (Version 1)**
- **Timeline**: Order 5–8 dated events from earliest to latest (drag-and-drop on laptop, `↑`/`↓` buttons on phone).
- **Grouping**: Sort 16 items into 4 hidden groups of 4 (Connections-style, 4 mistakes allowed).
- **Guess from Clues**: Progressive clues from hardest to easiest; fewer clues used = higher score.

---

## Architecture

```text
Visitor interest
   │
   ▼
1. Profiler (LLM)         → { topic, subtopics, difficulty, search_queries }
   │
   ▼
2. Wikipedia Retriever    → Plain-text extracts (fails fast with 422 if thin)
   │
   ▼
3. Planner (or random)    → Picks timeline / grouping / clues from fact signals
   │
   ▼
4. Generator (LLM JSON)   → Schema-constrained JSON spec (never code)
   │
   ▼
5. 3-Layer Verifier       → (a) Deterministic Python rules (0 tokens)
   │                        (b) Independent LLM fact-check vs. Wikipedia text
   │                        (c) Independent LLM blind solve (answers stripped)
   │                        ↳ Fails? Retry with feedback (up to MAX_RETRIES)
   ▼
6. SQLite + Browser UI    → Shareable /g/{id} link, server-side scoring, sources
```

### Why this design is interview-ready
- **Plug-in architecture**: Each format lives in `app/games/<format>/` (`schema.py`, `prompt.py`, `validator.py`, `plugin.py`) plus `static/screens/<format>.js`. The orchestrator, verifier loop, and API routes never hardcode format rules.
- **Swappable LLM provider**: Pipeline stages depend only on `LLMProvider.generate_json(...)` (`app/llm/base.py`), with separate model env vars for profiler, generator, and verifier (`GEMINI_*_MODEL`).
- **No answer leaks / anti-cheat**: `to_public_spec()` strips answers, dates, evidence quotes, and generation order. Scoring runs server-side via `POST /api/games/{id}/submit`, and multi-turn guesses (Grouping & Clues) use `POST /api/games/{id}/check`.
- **Quota protection that survives restarts**: Salted SHA-256 hashed client IPs (`client_ip_hash`) are checked against SQLite for short-window, daily per-IP, and global daily caps—no Redis needed and no raw IPs stored.
- **Persistent SQLite + logs**: Configured for Render Starter with a 1 GB persistent disk mounted at `/var/data` (`duub.sqlite3` + rotating `app.log`).

---

## Local Setup & Commands

```powershell
# 1. Create venv & install dependencies
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Configure environment (never commit .env)
copy .env.example .env
# Edit .env and add your GEMINI_API_KEY

# 3. Run unit & integration tests (zero API cost)
.venv\Scripts\python.exe -m pytest -v

# 4. Run the web server locally
.venv\Scripts\python.exe -m uvicorn app.main:app --reload
# Visit http://127.0.0.1:8000
```

## Evaluation (Planner vs. Random)

Every generation run logs: `interest`, `format`, `planner_mode`, `prompt_version`, `attempt_count`, `validation_result`, `failure_reasons_json`, `tokens_in`, `tokens_out`, `latency_ms`, plus player `start`, `complete` (`score`/`max_score`), and `rate` (`1–5`) events in SQLite.

Run the 20 fixed interests in [scripts/interests.txt](scripts/interests.txt) and export a CSV for hand-labeling:

```powershell
# Dry run (verify plan, 0 API tokens)
.venv\Scripts\python.exe -m scripts.eval_batch --mode both --dry-run

# Run planner only (20 games)
.venv\Scripts\python.exe -m scripts.eval_batch --mode planner

# Run planner vs. random A/B comparison (40 games)
.venv\Scripts\python.exe -m scripts.eval_batch --mode both
```

The exported CSV includes compact human-review summaries plus blank columns:
`human_factual_ok`, `human_solvable_fair`, `human_format_fit`, `human_fun_1_5`, `human_notes`.

### Measured Results (fill after running `eval_batch.py` + hand-labeling)

> No results are pre-filled or fabricated. Populate this table from your real CSV and `/api/stats` output.

| Mode | Runs | Pass Rate (1st try / after retry) | Insufficient Source | Avg Tokens (in / out) | Avg Latency (ms) | Hand-labeled Factual OK | Avg Fun Rating (1–5) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `planner` | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| `random` | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |

---

## Deployment

See [DEPLOY.md](DEPLOY.md) for the Render Starter + persistent disk (`/var/data`) Blueprint guide using [render.yaml](render.yaml) and [Dockerfile](Dockerfile).
