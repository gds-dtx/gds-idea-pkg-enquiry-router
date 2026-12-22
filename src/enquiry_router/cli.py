"""The `enquiry-router` command line: check an address book, run an evaluation, compare two runs."""

import asyncio
import getpass
import os
from datetime import datetime
from pathlib import Path

import click
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import ValidationError
from pydantic_ai.exceptions import ModelAPIError

from enquiry_router import comparison as comparison_module
from enquiry_router.config import RouterConfig
from enquiry_router.eval_cases import EvalFileError, load_eval_cases
from enquiry_router.evaluation import evaluate as run_evaluation
from enquiry_router.router import EnquiryRouter
from enquiry_router.scoring import EvalReport
from enquiry_router.validation import ValidationResult, validate_address_book_file

_EXISTING_FILE = click.Path(exists=True, dir_okay=False, path_type=Path)


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_name="gds-idea-pkg-enquiry-router", prog_name="enquiry-router")
def main() -> None:
    """Check an address book, measure how well enquiries are routed, and compare two runs."""


@main.command()
@click.argument("address_book", type=_EXISTING_FILE)
@click.option("--organisation", help="Recorded on a CSV address book, which has nowhere to say it.")
def validate(address_book: Path, organisation: str | None) -> None:
    """Check an address book (.json or .csv) and list every problem.

    Exits 0 if the address book is valid and 1 if it has problems.
    """
    result = _check_address_book(address_book, organisation)
    click.echo(result.summary())
    if not result.ok:
        raise click.exceptions.Exit(1)


@main.command()
@click.argument("address_book", type=_EXISTING_FILE)
@click.argument("eval_cases", type=_EXISTING_FILE)
@click.option(
    "-o",
    "--output",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Where to save the report. Default: eval-report-<date>-<time>.json in this folder.",
)
@click.option("--force", is_flag=True, help="Overwrite the report if it already exists.")
@click.option("--concurrency", type=click.IntRange(min=1), default=5, show_default=True, help="Cases routed at once.")
@click.option("--run-by", help="Who is running this, saved in the report. Default: your login name.")
@click.option("--organisation", help="Recorded on a CSV address book, which has nowhere to say it.")
@click.option("--model-id", help="Bedrock model ID, for this run only.")
@click.option("--region", help="AWS region, for this run only.")
@click.option("--retries", type=click.IntRange(0, 10), help="Times the model is asked again after an invalid answer.")
def evaluate(
    address_book: Path,
    eval_cases: Path,
    output: Path | None,
    force: bool,
    concurrency: int,
    run_by: str | None,
    organisation: str | None,
    model_id: str | None,
    region: str | None,
    retries: int | None,
) -> None:
    """Route every case in EVAL_CASES (a .jsonl file) and score the answers.

    The address book and the eval cases are checked first, and nothing is sent to the model if either has
    problems. Exits 0 when the run completes, however the scores look, and 1 if it could not run.
    """
    result = _check_address_book(address_book, organisation)
    if result.address_book is None:
        click.echo(result.summary(), err=True)
        raise click.ClickException("The address book has problems. Nothing was run.")
    try:
        cases = load_eval_cases(eval_cases)
    except EvalFileError as error:
        raise click.ClickException(f"The eval cases have problems. Nothing was run.\n{error}") from error

    report_path = output or Path(f"eval-report-{datetime.now():%Y%m%d-%H%M%S}.json")
    _check_report_can_be_saved(report_path, force)

    config = _build_config(model_id, region, retries)

    router = EnquiryRouter(result.address_book, config)
    try:
        report = asyncio.run(run_evaluation(router, cases, concurrency=concurrency, run_by=run_by or getpass.getuser()))
    except (BotoCoreError, ClientError, ModelAPIError) as error:
        raise click.ClickException(
            f"The run stopped because AWS or the model failed: {error}\nNo report was saved."
        ) from error

    report.save(report_path)
    click.echo(report.summary())
    click.echo(f"\nReport saved to {report_path}")


@main.command()
@click.argument("baseline", type=_EXISTING_FILE)
@click.argument("candidate", type=_EXISTING_FILE)
def compare(baseline: Path, candidate: Path) -> None:
    """Compare two saved reports: BASELINE (before) and CANDIDATE (after).

    Prints what changed, and says clearly if quality went down. Exits 0 whenever the comparison runs.
    """
    result = comparison_module.compare(_load_report(baseline), _load_report(candidate))
    click.echo(result.summary())


def _check_address_book(path: Path, organisation: str | None) -> ValidationResult:
    try:
        return validate_address_book_file(path, organisation=organisation)
    except ValueError as error:
        raise click.UsageError(str(error)) from error


def _build_config(model_id: str | None, region: str | None, retries: int | None) -> RouterConfig:
    """The settings, with any given on the command line replacing the usual ones."""
    overrides = {"model_id": model_id, "region": region, "retries": retries}
    try:
        return RouterConfig(**{name: value for name, value in overrides.items() if value is not None})
    except ValidationError as error:
        raise click.UsageError(f"Invalid setting: {error}") from error


def _check_report_can_be_saved(path: Path, force: bool) -> None:
    """Fail before the run, not after it, if the report could not be written."""
    if path.exists() and not force:
        raise click.ClickException(f"{path} already exists. Use --force to overwrite it, or choose another -o.")
    folder = path.parent
    if not folder.is_dir():
        raise click.ClickException(f"The folder {folder} does not exist, so the report could not be saved there.")
    if not os.access(folder, os.W_OK) or (path.exists() and not os.access(path, os.W_OK)):
        raise click.ClickException(f"{path} cannot be written to, so the report could not be saved there.")


def _load_report(path: Path) -> EvalReport:
    try:
        return EvalReport.load(path)
    except (ValidationError, ValueError) as error:
        raise click.ClickException(f"{path} is not an evaluation report saved by `enquiry-router evaluate`.") from error
