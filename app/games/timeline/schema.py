"""Pydantic schemas for the Timeline game plug-in."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TimelineEvent(BaseModel):
    """One dated event inside a Timeline game (contains the hidden answer)."""

    id: str = Field(..., description="Short unique ID such as e1, e2, ..., e6.")
    label: str = Field(..., min_length=3, max_length=120, description="Event title WITHOUT its year/date.")
    description: str = Field(
        ...,
        min_length=10,
        max_length=280,
        description="Concise factual clue/context WITHOUT revealing the year or exact date.",
    )
    year: int = Field(..., description="Integer year (use negative numbers for BCE, e.g. -44 for 44 BCE).")
    date_display: str = Field(..., min_length=1, max_length=40, description="Human-readable date, e.g. '1957' or '44 BCE'.")
    source_title: str = Field(..., min_length=1, description="Exact title of the retrieved Wikipedia article supporting this event.")
    evidence_quote: str = Field(
        ...,
        min_length=10,
        max_length=350,
        description="Short excerpt or tightly paraphrased sentence from the source confirming the event and year.",
    )


class TimelineSpec(BaseModel):
    """Full generated Timeline game specification (answers kept server-side)."""

    title: str = Field(..., min_length=3, max_length=100)
    prompt: str = Field(
        ...,
        min_length=10,
        max_length=220,
        description="Short friendly instruction telling the player what to order from earliest to latest.",
    )
    events: list[TimelineEvent] = Field(..., description="5 to 8 events with distinct years.")
    fun_fact: str = Field(
        default="",
        max_length=280,
        description="Optional short wrap-up fact grounded in the source, shown after submitting.",
    )


class ClaimCheck(BaseModel):
    """Fact-check verdict for a single Timeline event."""

    event_id: str
    supported_by_source: bool
    year_matches_source: bool
    reason: str


class TimelineFactCheckResult(BaseModel):
    """Structured response from the independent fact-check verifier LLM."""

    checks: list[ClaimCheck]
    overall_pass: bool


class TimelineBlindSolveResult(BaseModel):
    """Structured response from the blind-solve verifier LLM (no answers shown)."""

    ordered_event_ids: list[str]
    ambiguous_pairs: list[str] = Field(default_factory=list)
    notes: str = ""


class TimelineSubmission(BaseModel):
    """Player's submitted ordering from earliest to latest."""

    ordered_event_ids: list[str] = Field(..., min_length=1)
