"""Compare two evaluation reports: what changed, case by case, and why the scores may differ."""

from typing import Literal

from pydantic import BaseModel, computed_field

from enquiry_router.models import InputType
from enquiry_router.scoring import CaseOutcome, EvalReport, RunDetails, Status

ChangeKind = Literal["fixed", "broke", "still_wrong_different"]

_COMPARED_RUN_FIELDS = (
    "package_version",
    "model_id",
    "region",
    "retries",
    "address_book_hash",
    "eval_cases_hash",
)


class CaseChange(BaseModel):
    """A case that came out differently in the two reports."""

    case_id: str
    input_type: InputType
    expected_team_slug: str | None
    baseline_status: Status
    baseline_predicted: str | None
    candidate_status: Status
    candidate_predicted: str | None
    kind: ChangeKind


class ScoreComparison(BaseModel):
    """Accuracy on the cases both reports scored, before and after."""

    compared: int = 0
    baseline_correct: int = 0
    candidate_correct: int = 0

    @computed_field
    @property
    def baseline_accuracy(self) -> float | None:
        """Share of compared cases the baseline got right, or None when nothing was compared."""
        return self.baseline_correct / self.compared if self.compared else None

    @computed_field
    @property
    def candidate_accuracy(self) -> float | None:
        """Share of compared cases the candidate got right, or None when nothing was compared."""
        return self.candidate_correct / self.compared if self.compared else None

    @computed_field
    @property
    def change(self) -> float | None:
        """Candidate accuracy minus baseline accuracy, or None when nothing was compared."""
        if not self.compared:
            return None
        return (self.candidate_correct - self.baseline_correct) / self.compared


class ReportComparison(BaseModel):
    """What changed between a baseline report and a candidate report.

    Scores are for the cases both reports scored with the same label. Warnings say when that
    makes the comparison less reliable, and `summary()` shows them first.
    """

    overall: ScoreComparison
    by_input_type: dict[InputType, ScoreComparison]
    changes: list[CaseChange]
    not_comparable: dict[str, str]
    only_in_baseline: list[str]
    only_in_candidate: list[str]
    differences: list[str]
    warnings: list[str]

    @property
    def quality_went_down(self) -> bool:
        """True if the candidate got a lower share of the compared cases right than the baseline."""
        return self.overall.change is not None and self.overall.change < 0

    def changes_of(self, kind: ChangeKind) -> list[CaseChange]:
        """The changed cases of one kind: fixed, broke or still_wrong_different."""
        return [change for change in self.changes if change.kind == kind]

    def summary(self) -> str:
        """Plain-text comparison. Warnings come first so they cannot be missed."""
        lines: list[str] = []
        if self.warnings:
            bar = "!" * 70
            lines += [bar, *(f"WARNING: {warning}" for warning in self.warnings), bar, ""]

        lines += self._verdict()
        if self.differences:
            lines += ["What differs between the runs:", *(f"  {difference}" for difference in self.differences)]
        else:
            lines.append("The two runs used the same model, settings, address book and eval cases.")
        lines.append("")

        lines.append(_describe_change("Overall", self.overall))
        lines += [_describe_change(f"  {name}", score) for name, score in self.by_input_type.items()]

        for kind, title in (
            ("fixed", "Fixed (wrong before, correct now)"),
            ("broke", "Broke (correct before, wrong now)"),
            ("still_wrong_different", "Still wrong, but answered differently"),
        ):
            changes = self.changes_of(kind)
            if changes:
                lines += ["", f"{title}: {len(changes)}", *(_describe_case(change) for change in changes)]

        if self.not_comparable:
            lines += ["", f"Not compared: {len(self.not_comparable)}"]
            lines += [f"  {case_id}: {reason}" for case_id, reason in self.not_comparable.items()]
        if self.only_in_baseline:
            lines += ["", f"Only in the baseline report: {', '.join(self.only_in_baseline)}"]
        if self.only_in_candidate:
            lines += ["", f"Only in the candidate report: {', '.join(self.only_in_candidate)}"]
        return "\n".join(lines)

    def _verdict(self) -> list[str]:
        """The headline: loud if quality went down, a plain note if only some cases broke, else one line."""
        change = self.overall.change
        if change is None:
            return []
        broke = len(self.changes_of("broke"))
        fixed = len(self.changes_of("fixed"))
        before, after = _percent(self.overall.baseline_accuracy), _percent(self.overall.candidate_accuracy)
        if self.quality_went_down:
            bar = "!" * 70
            return [
                bar,
                f"QUALITY WENT DOWN: accuracy {before} -> {after} ({change * 100:+.1f} points). "
                f"{_cases(broke)} broke, {fixed} fixed.",
                bar,
                "",
            ]
        trend = "up" if change > 0 else "unchanged"
        if broke:
            now_wrong = "1 previously correct case is" if broke == 1 else f"{broke} previously correct cases are"
            return [f"Accuracy is {trend} ({before} -> {after}), but {now_wrong} now wrong (listed below).", ""]
        return [f"Accuracy is {trend} ({before} -> {after}). {_cases(fixed)} fixed, none broke.", ""]


def compare(baseline: EvalReport, candidate: EvalReport) -> ReportComparison:
    """Compare two reports. Only cases in both reports, with the same label, are scored against each other.

    Args:
        baseline: The report to compare against, such as the current address book or package version.
        candidate: The report for the change being tested.

    Returns:
        The score change, the cases that changed, and warnings if the two reports are not like for like.
    """
    baseline_by_id = {outcome.case_id: outcome for outcome in baseline.outcomes}
    candidate_by_id = {outcome.case_id: outcome for outcome in candidate.outcomes}
    shared = [case_id for case_id in baseline_by_id if case_id in candidate_by_id]
    only_in_baseline = [case_id for case_id in baseline_by_id if case_id not in candidate_by_id]
    only_in_candidate = [case_id for case_id in candidate_by_id if case_id not in baseline_by_id]

    overall = ScoreComparison()
    by_input_type: dict[InputType, ScoreComparison] = {}
    changes: list[CaseChange] = []
    not_comparable: dict[str, str] = {}
    label_changes = 0

    for case_id in shared:
        before, after = baseline_by_id[case_id], candidate_by_id[case_id]
        reason = _why_not_comparable(before, after)
        if reason:
            not_comparable[case_id] = reason
            if before.expected_team_slug != after.expected_team_slug:
                label_changes += 1
            continue
        for score in (overall, by_input_type.setdefault(before.input_type, ScoreComparison())):
            score.compared += 1
            if before.status == "correct":
                score.baseline_correct += 1
            if after.status == "correct":
                score.candidate_correct += 1
        kind = _change_kind(before, after)
        if kind:
            changes.append(
                CaseChange(
                    case_id=case_id,
                    input_type=before.input_type,
                    expected_team_slug=before.expected_team_slug,
                    baseline_status=before.status,
                    baseline_predicted=before.predicted_team_slug,
                    candidate_status=after.status,
                    candidate_predicted=after.predicted_team_slug,
                    kind=kind,
                )
            )

    return ReportComparison(
        overall=overall,
        by_input_type=by_input_type,
        changes=changes,
        not_comparable=not_comparable,
        only_in_baseline=only_in_baseline,
        only_in_candidate=only_in_candidate,
        differences=_run_differences(baseline.run, candidate.run),
        warnings=_warnings(
            baseline,
            candidate,
            compared=overall.compared,
            only_in_baseline=only_in_baseline,
            only_in_candidate=only_in_candidate,
            label_changes=label_changes,
            not_comparable=len(not_comparable),
        ),
    )


def _why_not_comparable(before: CaseOutcome, after: CaseOutcome) -> str | None:
    if before.expected_team_slug != after.expected_team_slug:
        was, now = before.expected_team_slug or "no_match", after.expected_team_slug or "no_match"
        return f"the label changed from {was} to {now}"
    if before.status == "excluded" and after.status == "excluded":
        return "the label is not in either address book"
    if before.status == "excluded":
        return "the label is not in the baseline address book"
    if after.status == "excluded":
        return "the label is not in the candidate address book"
    return None


def _change_kind(before: CaseOutcome, after: CaseOutcome) -> ChangeKind | None:
    if before.status == "correct" and after.status != "correct":
        return "broke"
    if before.status != "correct" and after.status == "correct":
        return "fixed"
    if before.status != "correct" and (before.status, before.predicted_team_slug) != (
        after.status,
        after.predicted_team_slug,
    ):
        return "still_wrong_different"
    return None


def _run_differences(baseline: RunDetails | None, candidate: RunDetails | None) -> list[str]:
    if baseline is None or candidate is None:
        return []
    differences = []
    for field in _COMPARED_RUN_FIELDS:
        before, after = getattr(baseline, field), getattr(candidate, field)
        if before != after:
            differences.append(f"{field}: {_short(before)} -> {_short(after)}")
    return differences


def _warnings(
    baseline: EvalReport,
    candidate: EvalReport,
    *,
    compared: int,
    only_in_baseline: list[str],
    only_in_candidate: list[str],
    label_changes: int,
    not_comparable: int,
) -> list[str]:
    warnings = []
    if baseline.run is None or candidate.run is None:
        warnings.append("a report has no run details, so it is not possible to tell what differs between the runs.")
    elif baseline.run.eval_cases_hash != candidate.run.eval_cases_hash:
        # Only checked when both reports have run details; otherwise the warning above already covers it.
        warnings.append(
            f"the eval cases are different in the two reports. Scores below are for the {compared} cases "
            "both scored with the same label, not for either full set."
        )
    if only_in_baseline or only_in_candidate:
        warnings.append(
            f"{len(only_in_baseline)} cases are only in the baseline report "
            f"and {len(only_in_candidate)} only in the candidate."
        )
    if label_changes:
        warnings.append(f"{label_changes} cases have a different label in each report and were not compared.")
    stale = not_comparable - label_changes
    if stale:
        warnings.append(f"{stale} cases were not compared because their label is not in an address book.")
    return warnings


def _short(value: object) -> str:
    text = str(value)
    return text[:19] if text.startswith("sha256:") else text


def _cases(count: int) -> str:
    return f"{count} case" if count == 1 else f"{count} cases"


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _describe_change(label: str, score: ScoreComparison) -> str:
    if score.change is None:
        return f"{label}: nothing to compare"
    return (
        f"{label}: {_percent(score.baseline_accuracy)} -> {_percent(score.candidate_accuracy)} "
        f"({score.change * 100:+.1f} points, {score.compared} cases compared)"
    )


def _describe_case(change: CaseChange) -> str:
    expected = change.expected_team_slug or "no_match"
    before = _answer(change.baseline_status, change.baseline_predicted)
    after = _answer(change.candidate_status, change.candidate_predicted)
    return f"  {change.case_id}: expected {expected}, was {before}, now {after}"


def _answer(status: Status, predicted: str | None) -> str:
    return "error" if status == "error" else predicted or "no_match"
