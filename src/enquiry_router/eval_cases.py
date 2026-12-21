"""Labelled examples for measuring routing accuracy, read from a JSONL file."""

from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from enquiry_router.models import InputType, NonEmptyStr, TeamSlug


class EvalFileError(ValueError):
    """The eval file has problems. The message lists every one, with line numbers."""


class EvalCase(BaseModel):
    """One enquiry and the team it should be routed to.

    `expected_team_slug` has no default, so `null` ("no team should match") has to be written out.
    The text must already have had personal data removed.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: NonEmptyStr
    input_type: InputType
    text: NonEmptyStr
    expected_team_slug: TeamSlug | None
    labelled_by: NonEmptyStr | None = None
    labelled_at: date | None = None
    notes: str = ""


def parse_eval_cases(text: str) -> list[EvalCase]:
    """Parse JSONL text, one case per line. Blank lines are skipped.

    Raises `EvalFileError` listing every bad line, duplicate `case_id` or an empty file.
    """
    cases: list[EvalCase] = []
    problems: list[str] = []
    first_line_of: dict[str, int] = {}

    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            case = EvalCase.model_validate_json(line)
        except ValidationError as error:
            problems.append(f"line {number}: {_describe(error)}")
            continue
        if case.case_id in first_line_of:
            problems.append(
                f"line {number}: duplicate case_id '{case.case_id}' (first used on line {first_line_of[case.case_id]})"
            )
            continue
        first_line_of[case.case_id] = number
        cases.append(case)

    if problems:
        raise EvalFileError("\n".join(problems))
    if not cases:
        raise EvalFileError("no cases found")
    return cases


def load_eval_cases(path: Path | str) -> list[EvalCase]:
    """Read and parse an eval file."""
    return parse_eval_cases(Path(path).read_text())


def _describe(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in problem['loc']) or 'line'}: {problem['msg']}"
        for problem in error.errors(include_url=False, include_input=False)
    )
