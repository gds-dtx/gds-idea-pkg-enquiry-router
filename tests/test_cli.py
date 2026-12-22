"""Tests for the command line, run in-process with a fake model so nothing calls AWS."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from botocore.exceptions import NoCredentialsError
from click.testing import CliRunner
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from enquiry_router.cli import main
from enquiry_router.eval_cases import EvalCase
from enquiry_router.models import AddressBook, RoutingResult
from enquiry_router.scoring import EvalReport, RunDetails, score_results

EXAMPLES = Path(__file__).parent.parent / "examples"

BOOK = {
    "entries": [
        {"team_slug": "grants", "team": "Grants Team", "topics": "Grant funding"},
        {"team_slug": "media", "team": "Media Team", "topics": "Broadcasting"},
    ]
}
CASES = [
    {"case_id": "a", "input_type": "pq", "text": "About grants.", "expected_team_slug": "grants"},
    {"case_id": "b", "input_type": "pq", "text": "About media.", "expected_team_slug": "media"},
    {"case_id": "c", "input_type": "correspondence", "text": "Weather.", "expected_team_slug": None},
]


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def files(tmp_path) -> dict[str, Path]:
    book = tmp_path / "book.json"
    book.write_text(json.dumps(BOOK))
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(json.dumps(case) + "\n" for case in CASES))
    return {"book": book, "cases": cases}


@pytest.fixture
def model_calls(monkeypatch) -> list[str]:
    """Swaps Bedrock for a fake model that answers by keyword, and records the text of each call."""
    calls: list[str] = []

    def respond(messages, info: AgentInfo) -> ModelResponse:
        text = next(
            p.content for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, UserPromptPart)
        )
        calls.append(text)
        slug = "grants" if "grants" in text else "media" if "media" in text else "no_match"
        args = {"reasoning": "Keyword.", "team_slug": slug}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    monkeypatch.setattr("enquiry_router.router.BedrockConverseModel", lambda *args, **kwargs: FunctionModel(respond))
    return calls


def failing_model(monkeypatch, error: Exception) -> None:
    def respond(messages, info: AgentInfo) -> ModelResponse:
        raise error

    monkeypatch.setattr("enquiry_router.router.BedrockConverseModel", lambda *args, **kwargs: FunctionModel(respond))


# ---- validate ----


def test_validate_says_ok_and_exits_zero(runner):
    result = runner.invoke(main, ["validate", str(EXAMPLES / "address_book.json")])

    assert result.exit_code == 0
    assert result.stdout.strip() == "OK: 10 teams."


def test_validate_lists_every_problem_and_exits_one(runner, tmp_path):
    path = tmp_path / "book.csv"
    path.write_text("team_slug,team,topics\ngrants,Grants Team,\nmedia,,Broadcasting\n")

    result = runner.invoke(main, ["validate", str(path)])

    assert result.exit_code == 1
    assert "2 problems in the address book:" in result.stdout
    assert "row 2 (grants): topics: Field required" in result.stdout
    assert "row 3 (media): team: Field required" in result.stdout


def test_validate_records_the_organisation_for_a_csv(runner, tmp_path):
    path = tmp_path / "book.csv"
    path.write_text("team_slug,team,topics\ngrants,Grants Team,Funding\n")

    assert runner.invoke(main, ["validate", str(path), "--organisation", "Example"]).exit_code == 0


def test_validate_rejects_a_missing_file_as_a_usage_error(runner, tmp_path):
    result = runner.invoke(main, ["validate", str(tmp_path / "nope.json")])

    assert result.exit_code == 2
    assert "does not exist" in result.stderr


def test_validate_rejects_an_unsupported_file_type_as_a_usage_error(runner, tmp_path):
    path = tmp_path / "book.xlsx"
    path.write_text("x")

    result = runner.invoke(main, ["validate", str(path)])

    assert result.exit_code == 2
    assert "unsupported file type '.xlsx'" in result.stderr


# ---- evaluate ----


def test_evaluate_scores_prints_and_saves_a_report(runner, files, model_calls, tmp_path, monkeypatch):
    monkeypatch.setattr("enquiry_router.cli.getpass.getuser", lambda: "tester")
    report_path = tmp_path / "out.json"

    result = runner.invoke(main, ["evaluate", str(files["book"]), str(files["cases"]), "-o", str(report_path)])

    assert result.exit_code == 0, result.output
    assert "Overall: 100.0% (3/3 scored" in result.stdout
    assert f"Report saved to {report_path}" in result.stdout
    saved = EvalReport.load(report_path)
    assert saved.run is not None and saved.run.run_by == "tester"
    assert len(model_calls) == 3


def test_evaluate_without_an_output_saves_a_dated_report_in_the_current_folder(
    runner, files, model_calls, tmp_path, monkeypatch
):
    workdir = tmp_path / "work"
    workdir.mkdir()
    monkeypatch.chdir(workdir)

    result = runner.invoke(main, ["evaluate", str(files["book"]), str(files["cases"])])

    saved = list(workdir.glob("eval-report-*.json"))
    assert result.exit_code == 0, result.output
    assert len(saved) == 1
    assert saved[0].name in result.stdout


def test_evaluate_settings_for_one_run_reach_the_report(runner, files, model_calls, tmp_path):
    report_path = tmp_path / "out.json"
    args = ["evaluate", str(files["book"]), str(files["cases"]), "-o", str(report_path)]

    runner.invoke(
        main, [*args, "--model-id", "eu.example", "--region", "eu-west-1", "--retries", "1", "--run-by", "jane"]
    )

    run = EvalReport.load(report_path).run
    assert (run.model_id, run.region, run.retries, run.run_by) == ("eu.example", "eu-west-1", 1, "jane")


def test_evaluate_does_not_run_if_the_address_book_has_problems(runner, files, model_calls):
    files["book"].write_text(json.dumps({"entries": [{"team_slug": "Bad Slug", "team": "x", "topics": "y"}]}))

    result = runner.invoke(main, ["evaluate", str(files["book"]), str(files["cases"])])

    assert result.exit_code == 1
    assert "entry 1 (Bad Slug)" in result.stderr
    assert "Nothing was run" in result.stderr
    assert model_calls == []


def test_evaluate_does_not_run_if_the_eval_cases_have_problems(runner, files, model_calls):
    files["cases"].write_text(json.dumps(CASES[0]) + "\nnot json\n")

    result = runner.invoke(main, ["evaluate", str(files["book"]), str(files["cases"])])

    assert result.exit_code == 1
    assert "line 2:" in result.stderr
    assert "Nothing was run" in result.stderr
    assert model_calls == []


def test_evaluate_refuses_to_overwrite_a_report_before_calling_the_model(runner, files, model_calls, tmp_path):
    report_path = tmp_path / "out.json"
    report_path.write_text("keep me")
    args = ["evaluate", str(files["book"]), str(files["cases"]), "-o", str(report_path)]

    refused = runner.invoke(main, args)

    assert refused.exit_code == 1
    assert "already exists" in refused.stderr and "--force" in refused.stderr
    assert report_path.read_text() == "keep me"
    assert model_calls == []

    forced = runner.invoke(main, [*args, "--force"])

    assert forced.exit_code == 0
    assert EvalReport.load(report_path).overall.scored == 3


def test_evaluate_checks_the_report_folder_before_calling_the_model(runner, files, model_calls, tmp_path):
    missing = tmp_path / "no-such-folder" / "out.json"

    result = runner.invoke(main, ["evaluate", str(files["book"]), str(files["cases"]), "-o", str(missing)])

    assert result.exit_code == 1
    assert "does not exist" in result.stderr
    assert model_calls == []


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="folder permissions are not enforced here")
def test_evaluate_checks_the_report_can_be_written_before_calling_the_model(runner, files, model_calls, tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        result = runner.invoke(
            main, ["evaluate", str(files["book"]), str(files["cases"]), "-o", str(locked / "out.json")]
        )
    finally:
        locked.chmod(0o700)

    assert result.exit_code == 1
    assert "cannot be written to" in result.stderr
    assert model_calls == []


@pytest.mark.parametrize(
    "error",
    [NoCredentialsError(), ModelHTTPError(status_code=429, model_name="m", body="Too many requests")],
    ids=["no-credentials", "throttled"],
)
def test_evaluate_stops_cleanly_on_an_aws_problem_and_saves_nothing(runner, files, monkeypatch, tmp_path, error):
    failing_model(monkeypatch, error)
    report_path = tmp_path / "out.json"

    result = runner.invoke(main, ["evaluate", str(files["book"]), str(files["cases"]), "-o", str(report_path)])

    assert result.exit_code == 1
    assert "AWS or the model failed" in result.stderr
    assert "No report was saved" in result.stderr
    assert not report_path.exists()


@pytest.mark.parametrize("option", [["--concurrency", "0"], ["--retries", "11"], ["--retries", "-1"]])
def test_evaluate_rejects_settings_out_of_range_as_usage_errors(runner, files, model_calls, option):
    result = runner.invoke(main, ["evaluate", str(files["book"]), str(files["cases"]), *option])

    assert result.exit_code == 2
    assert model_calls == []


def test_evaluate_rejects_an_empty_region(runner, files, model_calls):
    result = runner.invoke(main, ["evaluate", str(files["book"]), str(files["cases"]), "--region", ""])

    assert result.exit_code == 2
    assert "Invalid setting" in result.stderr


# ---- compare ----


def saved_report(path: Path, answers: dict[str, str | None]) -> Path:
    book = AddressBook.model_validate(BOOK)
    cases = [EvalCase.model_validate(case) for case in CASES]
    results = {
        case_id: RoutingResult(reference=case_id, team_slug=slug, reasoning="Because.")
        for case_id, slug in answers.items()
    }
    report = score_results(cases, results, book).model_copy(
        update={
            "run": RunDetails(
                package_version="0.2.0",
                model_id="m",
                region="eu-west-2",
                retries=3,
                address_book_hash="sha256:" + "a" * 64,
                eval_cases_hash="sha256:" + "c" * 64,
                run_at="2026-12-22T09:00:00Z",
            )
        }
    )
    report.save(path)
    return path


def test_compare_prints_the_comparison_and_exits_zero(runner, tmp_path):
    before = saved_report(tmp_path / "before.json", {"a": "media", "b": "media", "c": None})
    after = saved_report(tmp_path / "after.json", {"a": "grants", "b": "media", "c": None})

    result = runner.invoke(main, ["compare", str(before), str(after)])

    assert result.exit_code == 0
    assert "Accuracy is up (66.7% -> 100.0%). 1 case fixed, none broke." in result.stdout


def test_compare_exits_zero_even_when_quality_went_down_and_says_so(runner, tmp_path):
    before = saved_report(tmp_path / "before.json", {"a": "grants", "b": "media", "c": None})
    after = saved_report(tmp_path / "after.json", {"a": "media", "b": "grants", "c": None})

    result = runner.invoke(main, ["compare", str(before), str(after)])

    assert result.exit_code == 0
    assert "QUALITY WENT DOWN: accuracy 100.0% -> 33.3% (-66.7 points). 2 cases broke, 0 fixed." in result.stdout


def test_compare_rejects_a_file_that_is_not_a_report(runner, tmp_path):
    report = saved_report(tmp_path / "report.json", {"a": "grants", "b": "media", "c": None})
    other = tmp_path / "other.json"
    other.write_text('{"hello": "world"}')

    result = runner.invoke(main, ["compare", str(report), str(other)])

    assert result.exit_code == 1
    assert f"{other} is not an evaluation report" in result.stderr


# ---- running it ----


def test_importing_the_module_does_not_run_the_command():
    import runpy

    namespace = runpy.run_module("enquiry_router.__main__", run_name="not_main")

    assert callable(namespace["main"])


def test_it_runs_as_a_module():
    run = subprocess.run(
        [sys.executable, "-m", "enquiry_router", "--help"], capture_output=True, text=True, check=False
    )

    assert run.returncode == 0
    assert "Usage: enquiry-router" in run.stdout


def test_the_version_is_shown():
    result = CliRunner().invoke(main, ["--version"])

    assert result.exit_code == 0
    assert result.stdout.startswith("enquiry-router, version")
