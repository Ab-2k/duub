"""Unit tests for the Guess-from-Clues validator, answer leak guard, and progressive scorer."""

from __future__ import annotations

import pytest

from app.games.clues.schema import (
    ClueItem,
    CluesBlindSolveResult,
    CluesSpec,
    CluesSubmission,
)
from app.games.clues.validator import (
    check_move,
    evaluate_blind_solve,
    score_submission,
    to_public_spec,
    validate_clues_spec,
)
from app.pipeline.models import SourcePassage


def make_sources() -> list[SourcePassage]:
    return [
        SourcePassage(
            title="Ada Lovelace",
            url="https://en.wikipedia.org/wiki/Ada_Lovelace",
            extract="Born in 1815, daughter of poet Lord Byron. Worked with Charles Babbage on the Analytical Engine and published an algorithm in 1843.",
        )
    ]


def make_valid_clues() -> CluesSpec:
    return CluesSpec(
        title="Mystery Pioneer",
        prompt="Identify this historical figure in as few clues as possible.",
        answer="Ada Lovelace",
        accepted_answers=["Lovelace", "Augusta Ada King"],
        clues=[
            ClueItem(
                order=1,
                text="This 19th-century writer was the only legitimate child of a famous Romantic poet.",
                source_title="Ada Lovelace",
                evidence_quote="daughter of poet Lord Byron.",
            ),
            ClueItem(
                order=2,
                text="She held the noble title Countess of Lovelace? Wait no—this clue avoids her surname.",
                source_title="Ada Lovelace",
                evidence_quote="Born in 1815, daughter of poet Lord Byron.",
            ),
            ClueItem(
                order=3,
                text="She corresponded extensively with Charles Babbage about a mechanical calculating machine.",
                source_title="Ada Lovelace",
                evidence_quote="Worked with Charles Babbage on the Analytical Engine.",
            ),
            ClueItem(
                order=4,
                text="Her notes on the Analytical Engine included an algorithm widely cited as the first computer program.",
                source_title="Ada Lovelace",
                evidence_quote="published an algorithm in 1843.",
            ),
        ],
        summary="English mathematician celebrated for pioneering notes on the Analytical Engine.",
        source_title="Ada Lovelace",
    )


def test_valid_clues_pass_when_no_leak() -> None:
    spec = make_valid_clues()
    spec.clues[1].text = "She was born in 1815 in England and studied mathematics from a young age."
    outcome = validate_clues_spec(spec, make_sources(), topic="Early Computing")
    assert outcome.passed is True


def test_answer_repeating_user_topic_fails() -> None:
    """Regression test: answer must NOT simply repeat the topic the visitor typed."""
    spec = make_valid_clues()
    spec.clues[1].text = "She was born in 1815 in England and studied mathematics from a young age."
    same = validate_clues_spec(spec, make_sources(), topic="Ada Lovelace")
    assert same.passed is False
    assert any("repeats the visitor's own topic" in e for e in same.errors)

    # Trivial wrapper also caught
    spec.answer = "Ada Lovelace mathematician"
    wrapped = validate_clues_spec(spec, make_sources(), topic="Ada Lovelace")
    assert wrapped.passed is False

    # A specific sub-entity for a broad topic passes
    spec.answer = "Analytical Engine"
    sub = validate_clues_spec(
        spec,
        make_sources(),
        topic="Ada Lovelace",
    )
    assert not any("repeats the visitor's own topic" in e for e in sub.errors)

    # Reusing a previously played answer is rejected deterministically
    reused = validate_clues_spec(
        spec,
        make_sources(),
        topic="Early Computing",
        avoid_items=["analytical engine"],
    )
    assert reused.passed is False
    assert any("already used in a recent game" in e for e in reused.errors)


def test_answer_or_alias_leak_fails() -> None:
    spec = make_valid_clues()
    # Clue 2 contains the alias "Lovelace"
    spec.clues[3].text = "Ada Lovelace published an algorithm for the Analytical Engine."
    outcome = validate_clues_spec(spec, make_sources())
    assert outcome.passed is False
    assert any("Clue 2 leaks" in e for e in outcome.errors)
    assert any("Clue 4 leaks" in e for e in outcome.errors)


def test_bad_order_and_duplicates_fail() -> None:
    spec = make_valid_clues()
    spec.clues[1].text = spec.clues[0].text
    spec.clues[2].order = 99
    outcome = validate_clues_spec(spec, make_sources())
    assert outcome.passed is False
    assert any("Duplicate clue text" in e for e in outcome.errors)
    assert any("sequential" in e for e in outcome.errors)


def test_public_spec_strips_answer_and_evidence() -> None:
    spec = make_valid_clues()
    spec.clues[1].text = "She was born in 1815 in England and studied mathematics."
    public = to_public_spec(spec)
    assert "answer" not in public
    assert "accepted_answers" not in public
    assert "evidence_quote" not in public["clues"][0]
    assert public["max_score"] == 400


def test_blind_solve_and_incremental_check() -> None:
    spec = make_valid_clues()
    assert evaluate_blind_solve(spec, CluesBlindSolveResult(guessed_answer="lovelace")).passed is True
    assert evaluate_blind_solve(spec, CluesBlindSolveResult(guessed_answer="Grace Hopper")).passed is False

    assert check_move(spec, {"guess": "  the Ada Lovelace! "})["correct"] is True
    assert check_move(spec, {"guess": "Charles Babbage"})["correct"] is False
    with pytest.raises(ValueError):
        check_move(spec, {"guess": "   "})


def test_progressive_scoring_fewer_clues_higher_score() -> None:
    spec = make_valid_clues()
    s1 = score_submission(spec, CluesSubmission(guess="Ada Lovelace", clues_used=1))
    s3 = score_submission(spec, CluesSubmission(guess="Lovelace", clues_used=3))
    s_giveup = score_submission(spec, CluesSubmission(guess="Ada Lovelace", clues_used=2, gave_up=True))
    s_wrong = score_submission(spec, CluesSubmission(guess="Wrong", clues_used=4))

    assert s1["score"] == 400 and s1["is_perfect"] is True
    assert s3["score"] == 200 and s3["solved"] is True
    assert s_giveup["score"] == 0 and s_giveup["solved"] is False
    assert s_wrong["score"] == 0 and s_wrong["answer"] == "Ada Lovelace"
