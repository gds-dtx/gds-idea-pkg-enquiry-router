"""Run the router over labelled eval cases and score the results."""

import asyncio
import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version

from enquiry_router.eval_cases import EvalCase
from enquiry_router.models import AddressBook, Enquiry, RoutingResult
from enquiry_router.router import EnquiryRouter, RouterError
from enquiry_router.scoring import EvalReport, RunDetails, score_results

PACKAGE_NAME = "gds-idea-pkg-enquiry-router"


def hash_address_book(address_book: AddressBook) -> str:
    """A fingerprint of the address book's content. Any change to a team changes it."""
    return _hash(address_book.model_dump(mode="json"))


def hash_eval_cases(cases: Sequence[EvalCase]) -> str:
    """A fingerprint of what the cases ask and expect, whatever order they are in.

    Provenance (who labelled it, when, notes) is left out, so editing a note does not change the hash.
    """
    content = [
        {
            "case_id": case.case_id,
            "input_type": case.input_type,
            "text": case.text,
            "expected_team_slug": case.expected_team_slug,
        }
        for case in sorted(cases, key=lambda case: case.case_id)
    ]
    return _hash(content)


async def evaluate(
    router: EnquiryRouter,
    cases: Sequence[EvalCase],
    *,
    concurrency: int = 5,
    run_by: str | None = None,
) -> EvalReport:
    """Route every case and score the answers.

    Cases whose label is not in the address book are not routed, since they are not scored either.
    A `RouterError` counts as an error against the score. Any other error, such as missing AWS credentials
    or throttling, stops the run and is raised as it is, so a broken login cannot look like bad routing.

    Args:
        router: The router to evaluate.
        cases: The labelled cases. Their `case_id`s must be unique.
        concurrency: How many cases are routed at the same time.
        run_by: Who ran this, recorded in the report.

    Returns:
        The scored report, with run details.

    Raises:
        ValueError: If `concurrency` is below 1 or two cases share a `case_id`.
    """
    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")
    case_ids = [case.case_id for case in cases]
    duplicates = sorted(case_id for case_id, count in Counter(case_ids).items() if count > 1)
    if duplicates:
        raise ValueError(f"duplicate case_id: {', '.join(duplicates)}")

    slugs = {entry.team_slug for entry in router.address_book.entries}
    to_route = [case for case in cases if case.expected_team_slug is None or case.expected_team_slug in slugs]

    semaphore = asyncio.Semaphore(concurrency)

    async def route_case(case: EvalCase) -> RoutingResult | RouterError:
        async with semaphore:
            try:
                return await router.route(Enquiry(input_type=case.input_type, reference=case.case_id, text=case.text))
            except RouterError as error:
                return error

    # Not a TaskGroup: that wraps errors in an ExceptionGroup, and callers should get the original error.
    tasks = [asyncio.create_task(route_case(case)) for case in to_route]
    try:
        answers = await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    results = {case.case_id: answer for case, answer in zip(to_route, answers, strict=True)}
    report = score_results(cases, results, router.address_book)
    return report.model_copy(update={"run": _run_details(router, cases, run_by)})


def _run_details(router: EnquiryRouter, cases: Sequence[EvalCase], run_by: str | None) -> RunDetails:
    config = router.config
    return RunDetails(
        package_version=_package_version(),
        model_id=config.model_id,
        region=config.region,
        retries=config.retries,
        address_book_hash=hash_address_book(router.address_book),
        eval_cases_hash=hash_eval_cases(cases),
        run_at=datetime.now(UTC),
        run_by=run_by,
    )


def _package_version() -> str:
    try:
        return version(PACKAGE_NAME)
    except PackageNotFoundError:
        return "unknown"


def _hash(content: object) -> str:
    canonical = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
