"""Score routing results against labelled eval cases. No model calls happen here."""

import logging
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, computed_field

from enquiry_router.eval_cases import EvalCase
from enquiry_router.models import AddressBook, InputType, RoutingResult
from enquiry_router.router import RouterError

logger = logging.getLogger(__name__)

Status = Literal["correct", "wrong", "error", "excluded"]


class CaseOutcome(BaseModel):
    """What happened to one eval case.

    `excluded` means the label points at a team that is not in the address book, so the case is not scored.
    `error` means the router gave no valid answer. Errors count against the score.
    """

    case_id: str
    input_type: InputType
    expected_team_slug: str | None
    predicted_team_slug: str | None
    reasoning: str | None
    status: Status
    detail: str | None = None


class Score(BaseModel):
    """Counts for a group of cases. Excluded cases are not in the accuracy."""

    correct: int = 0
    wrong: int = 0
    errors: int = 0
    excluded: int = 0

    @computed_field
    @property
    def scored(self) -> int:
        return self.correct + self.wrong + self.errors

    @computed_field
    @property
    def accuracy(self) -> float | None:
        """Share of scored cases routed correctly, or None when nothing was scored."""
        return self.correct / self.scored if self.scored else None


class EvalReport(BaseModel):
    overall: Score
    by_input_type: dict[InputType, Score]
    outcomes: list[CaseOutcome]

    @property
    def stale_labels(self) -> list[CaseOutcome]:
        """Cases left out because their label is not in the address book."""
        return [outcome for outcome in self.outcomes if outcome.status == "excluded"]

    def summary(self) -> str:
        """Plain-text report. Stale labels come first so they cannot be missed."""
        lines: list[str] = []
        stale = self.stale_labels
        if stale:
            bar = "!" * 70
            lines += [
                bar,
                f"WARNING: {len(stale)} of {len(self.outcomes)} cases were NOT scored: "
                "their label is not in the address book.",
                *(f"  {outcome.case_id}: {outcome.detail}" for outcome in stale),
                "Fix or remove these labels. The accuracy below leaves them out.",
                bar,
                "",
            ]
        lines.append(_describe_score("Overall", self.overall))
        lines += [_describe_score(f"  {name}", score) for name, score in self.by_input_type.items()]
        problems = [outcome for outcome in self.outcomes if outcome.status in ("wrong", "error")]
        if problems:
            lines += ["", "Not routed correctly:"]
            lines += [_describe_problem(outcome) for outcome in problems]
        return "\n".join(lines)


def score_results(
    cases: Sequence[EvalCase],
    results: Mapping[str, RoutingResult | RouterError],
    address_book: AddressBook,
) -> EvalReport:
    """Compare results to labels. `results` is keyed by `case_id`.

    A case with no result counts as an error. Results for unknown case ids raise `ValueError`.
    """
    unknown = sorted(set(results) - {case.case_id for case in cases})
    if unknown:
        raise ValueError(f"results for unknown case ids: {', '.join(unknown)}")

    slugs = {entry.team_slug for entry in address_book.entries}
    outcomes = [_outcome(case, results.get(case.case_id), slugs) for case in cases]

    overall = Score()
    by_input_type: dict[InputType, Score] = {}
    for outcome in outcomes:
        for score in (overall, by_input_type.setdefault(outcome.input_type, Score())):
            _count(score, outcome.status)

    report = EvalReport(overall=overall, by_input_type=by_input_type, outcomes=outcomes)
    if report.stale_labels:
        logger.warning(
            "%d eval cases not scored, label not in address book: %s",
            len(report.stale_labels),
            ", ".join(outcome.case_id for outcome in report.stale_labels),
        )
    return report


def _outcome(case: EvalCase, result: RoutingResult | RouterError | None, slugs: set[str]) -> CaseOutcome:
    predicted = result.team_slug if isinstance(result, RoutingResult) else None
    reasoning = result.reasoning if isinstance(result, RoutingResult) else None
    base = {
        "case_id": case.case_id,
        "input_type": case.input_type,
        "expected_team_slug": case.expected_team_slug,
        "predicted_team_slug": predicted,
        "reasoning": reasoning,
    }

    if case.expected_team_slug is not None and case.expected_team_slug not in slugs:
        return CaseOutcome(
            **base, status="excluded", detail=f"label '{case.expected_team_slug}' is not in the address book"
        )
    if result is None:
        return CaseOutcome(**base, status="error", detail="no result recorded")
    if isinstance(result, RouterError):
        return CaseOutcome(**base, status="error", detail=str(result))
    status: Status = "correct" if predicted == case.expected_team_slug else "wrong"
    return CaseOutcome(**base, status=status)


def _count(score: Score, status: Status) -> None:
    if status == "correct":
        score.correct += 1
    elif status == "wrong":
        score.wrong += 1
    elif status == "error":
        score.errors += 1
    else:
        score.excluded += 1


def _describe_score(label: str, score: Score) -> str:
    accuracy = "n/a" if score.accuracy is None else f"{score.accuracy:.1%}"
    return (
        f"{label}: {accuracy} ({score.correct}/{score.scored} scored, {score.errors} errors, {score.excluded} excluded)"
    )


def _describe_problem(outcome: CaseOutcome) -> str:
    expected = outcome.expected_team_slug or "no_match"
    if outcome.status == "error":
        return f"  {outcome.case_id}: expected {expected}, error: {outcome.detail}"
    return f"  {outcome.case_id}: expected {expected}, got {outcome.predicted_team_slug or 'no_match'}"
