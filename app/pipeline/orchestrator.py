"""End-to-end game generation orchestrator with retries and full SQLite telemetry."""

from __future__ import annotations

import logging
import secrets
import time
from typing import Callable

from app.config import Settings
from app.db import get_recent_games_for_interest, log_generation_run, save_game
from app.games.registry import get_plugin
from app.llm.base import LLMError, LLMProvider
from app.pipeline.generator import generate_game_spec
from app.pipeline.models import (
    InsufficientSourceError,
    InterestProfile,
    PipelineError,
    PipelineResult,
    SourcePassage,
    TokenUsage,
)
from app.pipeline.planner import choose_format
from app.pipeline.profiler import profile_interest
from app.pipeline.retriever import retrieve_wikipedia_sources
from app.pipeline.verifier import verify_game_spec

logger = logging.getLogger(__name__)

RetrieverFn = Callable[[InterestProfile], list[SourcePassage]]


def _generate_game_id() -> str:
    """Short URL-safe slug for shareable /g/{id} links."""
    return secrets.token_urlsafe(6)


def run_generation_pipeline(
    interest: str,
    *,
    settings: Settings,
    llm: LLMProvider,
    retriever: RetrieverFn | None = None,
    client_ip_hash: str | None = None,
    visitor_id: str | None = None,
    planner_mode: str | None = None,
    forced_format: str | None = None,
    use_recent_history: bool = True,
) -> PipelineResult:
    """Run Steps 1-5, retry failed verifications, persist game & run telemetry."""
    cleaned_interest = " ".join(interest.strip().split())
    if len(cleaned_interest) < 2:
        raise InsufficientSourceError("Please enter a topic with at least a couple of characters.")

    active_mode = (planner_mode or settings.planner_mode).lower()
    usage = TokenUsage()
    wall_start = time.perf_counter()

    chosen_format: str | None = None
    prompt_version: str | None = None
    attempts = 0
    all_failures: list[str] = []

    try:
        # Step 1: Profile the visitor's interest
        profile = profile_interest(
            cleaned_interest,
            llm=llm,
            model=settings.model_for_role("profiler"),
            usage=usage,
        )

        # Step 2: Retrieve Wikipedia source text (fail fast if insufficient)
        active_retriever = retriever or retrieve_wikipedia_sources
        sources = active_retriever(profile)

        # Check recent games for THIS visitor & topic to rotate formats & avoid repeats
        recent_games = (
            get_recent_games_for_interest(
                settings.database_path,
                cleaned_interest,
                visitor_id=visitor_id,
                limit=5,
            )
            if use_recent_history and visitor_id and active_mode == "planner" and not forced_format
            else []
        )
        recent_formats = [g["format"] for g in recent_games if g.get("format")]
        # Cap avoid_answers at 5 unique recent answers so Wikipedia sources aren't exhausted
        avoid_answers = list(
            dict.fromkeys(str(g["answer"]) for g in recent_games if g.get("answer"))
        )[:5]

        # Step 3: Pick a game format
        chosen_format = choose_format(
            profile,
            sources,
            planner_mode=active_mode,
            forced_format=forced_format,
            recent_formats=recent_formats or None,
        )
        plugin = get_plugin(chosen_format)
        prompt_version = plugin.prompt_version
        plugin_avoid = avoid_answers if chosen_format == "clues" else None

        # Steps 4 & 5: Generate -> Verify -> Retry with failure feedback
        feedback: list[str] | None = None
        verified_spec = None
        max_attempts = settings.max_retries + 1

        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            candidate = generate_game_spec(
                plugin,
                profile,
                sources,
                llm=llm,
                model=settings.model_for_role("generator"),
                usage=usage,
                feedback=feedback,
                avoid_items=plugin_avoid,
            )
            report = verify_game_spec(
                plugin,
                candidate,
                sources,
                llm=llm,
                model=settings.model_for_role("verifier"),
                usage=usage,
                profile=profile,
                avoid_items=plugin_avoid,
            )
            if report.passed:
                verified_spec = candidate
                break

            tagged_errors = [f"[attempt {attempt}:{report.stage_failed}] {err}" for err in report.errors]
            all_failures.extend(tagged_errors)
            feedback = report.errors
            logger.warning(
                "verification_failed interest=%r format=%s attempt=%d/%d stage=%s errors=%s",
                cleaned_interest,
                chosen_format,
                attempt,
                max_attempts,
                report.stage_failed,
                report.errors,
            )

        total_latency_ms = int((time.perf_counter() - wall_start) * 1000)

        if verified_spec is None:
            log_generation_run(
                settings.database_path,
                game_id=None,
                interest=cleaned_interest,
                game_format=chosen_format,
                planner_mode=active_mode,
                prompt_version=prompt_version,
                attempt_count=attempts,
                validation_result="failed_max_retries",
                failure_reasons=all_failures,
                tokens_in=usage.tokens_in,
                tokens_out=usage.tokens_out,
                latency_ms=total_latency_ms,
                status="failed",
                error_message="Exhausted retry limit before passing verification.",
                client_ip_hash=client_ip_hash,
            )
            raise PipelineError(
                "I couldn't build a fully fact-checked puzzle for that topic after a few tries. "
                "Please try rephrasing or picking a slightly different interest."
            )

        # Persist verified game & telemetry
        game_id = _generate_game_id()
        spec_dict = verified_spec.model_dump()
        citations = [src.to_citation() for src in sources]

        save_game(
            settings.database_path,
            game_id=game_id,
            interest=cleaned_interest,
            profile=profile.model_dump(),
            game_format=chosen_format,
            planner_mode=active_mode,
            prompt_version=prompt_version,
            spec=spec_dict,
            sources=citations,
            visitor_id=visitor_id,
        )
        log_generation_run(
            settings.database_path,
            game_id=game_id,
            interest=cleaned_interest,
            game_format=chosen_format,
            planner_mode=active_mode,
            prompt_version=prompt_version,
            attempt_count=attempts,
            validation_result="passed" if attempts == 1 else "passed_after_retry",
            failure_reasons=all_failures,
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            latency_ms=total_latency_ms,
            status="ok",
            client_ip_hash=client_ip_hash,
        )

        public_spec = plugin.to_public_spec(verified_spec)
        return PipelineResult(
            game_id=game_id,
            interest=cleaned_interest,
            profile=profile,
            game_format=chosen_format,
            planner_mode=active_mode,
            prompt_version=prompt_version,
            title=str(public_spec.get("title", cleaned_interest)),
            public_spec=public_spec,
            sources=sources,
            attempt_count=attempts,
            usage=TokenUsage(
                tokens_in=usage.tokens_in,
                tokens_out=usage.tokens_out,
                latency_ms=total_latency_ms,
            ),
        )

    except InsufficientSourceError as exc:
        total_latency_ms = int((time.perf_counter() - wall_start) * 1000)
        log_generation_run(
            settings.database_path,
            game_id=None,
            interest=cleaned_interest,
            game_format=chosen_format,
            planner_mode=active_mode,
            prompt_version=prompt_version,
            attempt_count=attempts,
            validation_result="insufficient_source",
            failure_reasons=[str(exc)],
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            latency_ms=total_latency_ms,
            status="insufficient_source",
            error_message=str(exc),
            client_ip_hash=client_ip_hash,
        )
        raise

    except (LLMError, PipelineError) as exc:
        if isinstance(exc, PipelineError):
            raise
        total_latency_ms = int((time.perf_counter() - wall_start) * 1000)
        log_generation_run(
            settings.database_path,
            game_id=None,
            interest=cleaned_interest,
            game_format=chosen_format,
            planner_mode=active_mode,
            prompt_version=prompt_version,
            attempt_count=attempts,
            validation_result="llm_error",
            failure_reasons=all_failures + [str(exc)],
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            latency_ms=total_latency_ms,
            status="error",
            error_message=str(exc),
            client_ip_hash=client_ip_hash,
        )
        raise PipelineError(f"Generation service error: {exc}") from exc
