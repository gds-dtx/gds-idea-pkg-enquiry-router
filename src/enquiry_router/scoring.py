"""Score routing results against labelled eval cases. No model calls happen here."""

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Literal, assert_never

from pydantic import BaseModel, computed_field

from enquiry_router.eval_cases import EvalCase
from enquiry_router.models import AddressBook, InputType, NonEmptyStr, RoutingResult, TeamSlug
from enquiry_router.router import RouterError

logger = logging.getLogger(__name__)

Status = Literal["correct", "wrong", "error", "excluded"]


class CaseOutcome(BaseModel):
    """What happened to one eval case.

    `excluded` means the label points at a team that is not in the address book, so the case is not scored.
    `error` means the router gave no valid answer. Errors count against the score.
    """

    case_id: NonEmptyStr
    input_type: InputType
    expected_team_slug: TeamSlug | None
    predicted_team_slug: TeamSlug | None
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
        """Cases that count towards the accuracy: correct, wrong and errors."""
        return self.correct + self.wrong + self.errors

    @computed_field
    @property
    def accuracy(self) -> float | None:
        """Share of scored cases routed correctly, or None when nothing was scored."""
        return self.correct / self.scored if self.scored else None


class RunDetails(BaseModel):
    """What produced a report, so two scores can be compared fairly.

    Both hashes cover content only. `address_book_hash` changes if any field of any team changes. The eval
    cases hash covers each case's id, type, text and label, so it ignores order and notes. See `hash_address_book`
    and `hash_eval_cases` in `enquiry_router.evaluation`.
    """

    package_version: str
    model_id: str
    region: str
    retries: int
    address_book_hash: str
    eval_cases_hash: str
    run_at: datetime
    run_by: str | None = None


class EvalReport(BaseModel):
    """The result of scoring a set of eval cases: totals, totals per input type and every case's outcome.

    `run` is set when the report comes from `evaluate`, and is empty when scoring results directly.
    """

    overall: Score
    by_input_type: dict[InputType, Score]
    outcomes: list[CaseOutcome]
    run: RunDetails | None = None

    def save(self, path: Path | str) -> None:
        """Write the report as JSON, so it can be compared with a later one."""
        Path(path).write_text(self.model_dump_json(indent=2) + "\n")

    @classmethod
    def load(cls, path: Path | str) -> "EvalReport":
        """Read a report written by `save`."""
        return cls.model_validate_json(Path(path).read_text())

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
        if self.run:
            lines.append(_describe_run(self.run))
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
    """Compare results to labels.

    Args:
        cases: The labelled eval cases.
        results: What the router returned for each case, keyed by `case_id`. A case with no entry counts as
            an error.
        address_book: The book the results were routed with. Cases labelled with a team that is not in it
            are excluded from the score.

    Returns:
        The report, with accuracy overall and per input type and an outcome for every case.

    Raises:
        ValueError: If `results` has a `case_id` that is not in `cases`.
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
    routed = result if isinstance(result, RoutingResult) else None
    status: Status
    detail: str | None = None

    if case.expected_team_slug is not None and case.expected_team_slug not in slugs:
        status, detail = "excluded", f"label '{case.expected_team_slug}' is not in the address book"
    elif result is None:
        status, detail = "error", "no result recorded"
    elif routed is None:
        status, detail = "error", str(result)
    else:
        status = "correct" if routed.team_slug == case.expected_team_slug else "wrong"

    return CaseOutcome(
        case_id=case.case_id,
        input_type=case.input_type,
        expected_team_slug=case.expected_team_slug,
        predicted_team_slug=routed.team_slug if routed else None,
        reasoning=routed.reasoning if routed else None,
        status=status,
        detail=detail,
    )


def _count(score: Score, status: Status) -> None:
    if status == "correct":
        score.correct += 1
    elif status == "wrong":
        score.wrong += 1
    elif status == "error":
        score.errors += 1
    elif status == "excluded":
        score.excluded += 1
    else:
        assert_never(status)


def _describe_run(run: RunDetails) -> str:
    who = f" by {run.run_by}" if run.run_by else ""
    return (
        f"Run: {run.model_id} in {run.region}, retries {run.retries}, enquiry-router {run.package_version}, "
        f"{run.run_at:%Y-%m-%d %H:%M} UTC{who}\n"
        f"     address book {run.address_book_hash[:19]}, eval cases {run.eval_cases_hash[:19]}"
    )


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
