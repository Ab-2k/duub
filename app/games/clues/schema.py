"""Pydantic schemas for the Guess-from-Clues plug-in."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ClueItem(BaseModel):
    """One progressive clue (1=broadest/hardest, 5=most specific/easiest)."""

    order: int = Field(..., ge=1, le=6)
    text: str = Field(..., min_length=12, max_length=500, description="Factual clue that does NOT name the answer.")
    source_title: str = Field(..., min_length=1)
    evidence_quote: str = Field(..., min_length=10, max_length=1000)


class CluesSpec(BaseModel):
    """Full generated Guess-from-Clues spec (answer kept strictly server-side)."""

    title: str = Field(..., min_length=3, max_length=160)
    prompt: str = Field(..., min_length=10, max_length=350)
    answer: str = Field(..., min_length=2, max_length=120, description="Canonical answer name.")
    accepted_answers: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Common valid aliases or short forms (e.g. surname or acronym).",
    )
    clues: list[ClueItem] = Field(..., description="4 to 5 progressive clues from hardest to easiest.")
    summary: str = Field(..., min_length=10, max_length=500, description="Short wrap-up revealed after the game ends.")
    source_title: str = Field(..., min_length=1)
    fun_fact: str = Field(default="", max_length=500)


class ClueFactCheck(BaseModel):
    order: int
    supported_by_source: bool
    reason: str


class CluesFactCheckResult(BaseModel):
    checks: list[ClueFactCheck]
    overall_pass: bool


class CluesBlindSolveResult(BaseModel):
    guessed_answer: str
    confidence: str = ""
    notes: str = ""


class CluesSubmission(BaseModel):
    guess: str = Field(default="", max_length=120)
    clues_used: int = Field(..., ge=1, le=6)
    gave_up: bool = False
