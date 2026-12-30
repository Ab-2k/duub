"""Pydantic schemas for the Grouping puzzle plug-in (16 items, 4 hidden groups)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class GroupCategory(BaseModel):
    """One hidden group of exactly 4 related items."""

    id: str = Field(..., description="Short unique ID such as g1, g2, g3, g4.")
    name: str = Field(..., min_length=3, max_length=120, description="Hidden category label connecting the 4 items.")
    difficulty: int = Field(..., ge=1, le=4, description="1=easiest, 4=trickiest; use 1,2,3,4 across the four groups.")
    items: list[str] = Field(..., description="Exactly 4 concise, distinct items belonging to this group.")
    explanation: str = Field(..., min_length=10, max_length=450, description="Short factual explanation of the connection.")
    source_title: str = Field(..., min_length=1, description="Exact title of the supporting Wikipedia article.")
    evidence_quote: str = Field(..., min_length=10, max_length=1000, description="Short excerpt from the source supporting this group.")


class GroupingSpec(BaseModel):
    """Full generated Grouping puzzle spec (hidden groups kept server-side)."""

    title: str = Field(..., min_length=3, max_length=160)
    prompt: str = Field(..., min_length=10, max_length=350)
    groups: list[GroupCategory] = Field(..., description="Exactly 4 groups of 4 items (16 total).")
    fun_fact: str = Field(default="", max_length=500)


class GroupFactCheck(BaseModel):
    group_id: str
    supported_by_source: bool
    all_items_fit: bool
    reason: str


class GroupingFactCheckResult(BaseModel):
    checks: list[GroupFactCheck]
    overall_pass: bool


class GroupingBlindSolveResult(BaseModel):
    """Blind solver partitions the 16 shuffled items into 4 groups of 4."""

    predicted_groups: list[list[str]]
    notes: str = ""


class GroupingSubmission(BaseModel):
    """Final state submitted when player solves all 4 groups or runs out of tries."""

    solved_group_ids: list[str] = Field(default_factory=list)
    mistakes: int = Field(default=0, ge=0, le=10)
