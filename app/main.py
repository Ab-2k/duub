"""FastAPI application entry point and API routes."""

from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from app.config import Settings, configure_logging, get_settings
from app.db import active_backend_name, configure_turso, get_game, get_summary_stats, init_db, log_play_event
from app.games.registry import get_plugin, list_format_names
from app.llm.base import LLMError, LLMProvider
from app.llm.factory import get_llm_provider
from app.pipeline.models import InsufficientSourceError, PipelineError
from app.pipeline.orchestrator import run_generation_pipeline
from app.rate_limit import check_rate_limit, extract_client_ip, hash_ip

try:
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Initialize logging and persistent SQLite schema on startup."""
    settings = get_settings()
    configure_logging(settings)
    configure_turso(settings.turso_database_url, settings.turso_auth_token)
    init_db(settings.database_path)
    logger.info(
        "app_startup env=%s storage=%s db=%s provider=%s planner_mode=%s formats=%s",
        settings.app_env,
        active_backend_name(),
        settings.database_path,
        settings.llm_provider,
        settings.planner_mode,
        list_format_names(),
    )
    yield


app = FastAPI(
    title="Fact-Checked AI Game Engine",
    version="0.4.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Attach basic browser security headers on every response."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def home_page() -> FileResponse:
    """Serve the home page."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/g/{game_id}", include_in_schema=False)
def game_page(game_id: str) -> FileResponse:  # noqa: ARG001
    """Serve the shareable game shell; app.js fetches the puzzle via /api/games/{id}."""
    return FileResponse(STATIC_DIR / "game.html")


def get_app_settings() -> Settings:
    return get_settings()


def get_provider(settings: Settings = Depends(get_app_settings)) -> LLMProvider:
    try:
        return get_llm_provider(settings)
    except LLMError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


class CreateGameRequest(BaseModel):
    interest: str = Field(..., min_length=2, max_length=120)
    planner_mode: str | None = Field(default=None, pattern="^(planner|random)$")


class RateGameRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)


@app.get("/api/health")
def health_check(settings: Settings = Depends(get_app_settings)) -> dict[str, object]:
    """Lightweight liveness check confirming SQLite is reachable (no secrets)."""
    stats = get_summary_stats(settings.database_path)
    return {
        "status": "ok",
        "env": settings.app_env,
        "storage_backend": active_backend_name(),
        "llm_provider": settings.llm_provider,
        "llm_key_configured": bool(
            settings.gemini_api_key and settings.gemini_api_key != "your-gemini-api-key-here"
        ),
        "planner_mode": settings.planner_mode,
        "formats": list_format_names(),
        "games_created": stats["games_created"],
    }


@app.get("/api/stats")
def stats(settings: Settings = Depends(get_app_settings)) -> dict[str, object]:
    """Aggregate real metrics from SQLite."""
    return get_summary_stats(settings.database_path)


VISITOR_COOKIE_NAME = "duub_visitor_id"


@app.post("/api/games")
def create_game(
    body: CreateGameRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_app_settings),
    llm: LLMProvider = Depends(get_provider),
) -> dict[str, Any]:
    """Run the fact-checked generation pipeline and return a shareable game."""
    ip_hash = hash_ip(extract_client_ip(request), settings.ip_hash_salt)
    limit = check_rate_limit(settings, ip_hash)
    if not limit.allowed:
        headers = {"Retry-After": str(limit.retry_after_seconds or 600)}
        raise HTTPException(status_code=429, detail=limit.reason, headers=headers)

    visitor_id = request.cookies.get(VISITOR_COOKIE_NAME)
    is_new_visitor = not visitor_id
    if is_new_visitor:
        visitor_id = secrets.token_urlsafe(12)

    try:
        result = run_generation_pipeline(
            body.interest,
            settings=settings,
            llm=llm,
            client_ip_hash=ip_hash,
            visitor_id=visitor_id,
            planner_mode=body.planner_mode,
        )
    except InsufficientSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if is_new_visitor and visitor_id:
        response.set_cookie(
            key=VISITOR_COOKIE_NAME,
            value=visitor_id,
            httponly=True,
            samesite="lax",
            secure=(settings.app_env == "production"),
            max_age=60 * 60 * 24 * 180,
        )

    return {
        "game_id": result.game_id,
        "share_url": f"{settings.public_base_url}/g/{result.game_id}",
        "path": f"/g/{result.game_id}",
        "interest": result.interest,
        "format": result.game_format,
        "planner_mode": result.planner_mode,
        "prompt_version": result.prompt_version,
        "title": result.title,
        "public_spec": result.public_spec,
        "sources": [s.to_citation() for s in result.sources],
    }


@app.get("/api/games/{game_id}")
def fetch_game(
    game_id: str,
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    """Return a stored game with answers stripped out for browser play."""
    game = get_game(settings.database_path, game_id)
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found.")

    plugin = get_plugin(game["format"])
    spec_obj = plugin.spec_model.model_validate(game["spec"])
    public_spec = plugin.to_public_spec(spec_obj)

    log_play_event(settings.database_path, game_id=game_id, event_type="start")

    return {
        "game_id": game["id"],
        "share_url": f"{settings.public_base_url}/g/{game['id']}",
        "interest": game["interest"],
        "profile": game["profile"],
        "format": game["format"],
        "prompt_version": game["prompt_version"],
        "public_spec": public_spec,
        "sources": game["sources"],
        "created_at": game["created_at"],
    }


@app.post("/api/games/{game_id}/check")
def check_game_move(
    game_id: str,
    payload: dict[str, Any],
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    """Server-side incremental check for multi-turn games (Grouping, Clues)."""
    game = get_game(settings.database_path, game_id)
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found.")

    plugin = get_plugin(game["format"])
    spec_obj = plugin.spec_model.model_validate(game["spec"])
    try:
        return plugin.check_move(spec_obj, payload)
    except NotImplementedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/games/{game_id}/submit")
def submit_game(
    game_id: str,
    payload: dict[str, Any],
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    """Score a player's answer server-side and reveal verified facts/sources."""
    game = get_game(settings.database_path, game_id)
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found.")

    plugin = get_plugin(game["format"])
    spec_obj = plugin.spec_model.model_validate(game["spec"])
    try:
        submission = plugin.submission_model.model_validate(payload)
        result = plugin.score_submission(spec_obj, submission)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid submission: {exc}") from exc

    log_play_event(
        settings.database_path,
        game_id=game_id,
        event_type="complete",
        score=float(result["score"]),
        max_score=float(result["max_score"]),
        details={
            "pairwise_accuracy": result.get("pairwise_accuracy"),
            "mistakes": result.get("mistakes"),
            "clues_used": result.get("clues_used"),
        },
    )
    return result


@app.post("/api/games/{game_id}/rate")
def rate_game(
    game_id: str,
    body: RateGameRequest,
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    """Record a 1-5 fun rating for a game."""
    game = get_game(settings.database_path, game_id)
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found.")
    log_play_event(
        settings.database_path,
        game_id=game_id,
        event_type="rate",
        rating=body.rating,
    )
    return {"status": "recorded", "game_id": game_id, "rating": body.rating}
