"""The example files are valid, so the README and script keep working."""

import subprocess
import sys
from pathlib import Path

from enquiry_router import AddressBook
from enquiry_router.eval_cases import load_eval_cases

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_example_address_book_is_valid():
    book = AddressBook.model_validate_json((EXAMPLES / "address_book.json").read_text())

    slugs = {entry.team_slug for entry in book.entries}
    assert {"harbour-grants", "lifeboat-funding"} <= slugs  # the deliberately close pair the README mentions
    assert book.organisation and "fictional" in book.organisation


def test_try_it_script_shows_the_prompt_without_calling_a_model():
    run = subprocess.run(
        [sys.executable, str(EXAMPLES / "try_it.py"), "--show-prompt"], capture_output=True, text=True, check=False
    )

    assert run.returncode == 0, run.stderr
    assert "[harbour-grants]" in run.stdout
    assert '"no_match"' in run.stdout


def test_try_it_script_rejects_an_empty_region():
    run = subprocess.run(
        [sys.executable, str(EXAMPLES / "try_it.py"), "--region", "", "anything"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert run.returncode != 0
    assert "region" in run.stderr


def test_example_eval_cases_are_valid_and_match_the_example_address_book():
    book = AddressBook.model_validate_json((EXAMPLES / "address_book.json").read_text())
    cases = load_eval_cases(EXAMPLES / "eval_cases.jsonl")
    slugs = {entry.team_slug for entry in book.entries}

    assert {case.input_type for case in cases} == {"pq", "correspondence"}
    assert any(case.expected_team_slug is None for case in cases)
    assert {case.expected_team_slug for case in cases if case.expected_team_slug} <= slugs
