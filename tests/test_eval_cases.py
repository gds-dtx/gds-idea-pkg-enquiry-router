"""Tests for reading eval cases."""

import json
from datetime import date

import pytest

from enquiry_router.eval_cases import EvalFileError, parse_eval_cases


def line(**overrides) -> str:
    case = {"case_id": "c1", "input_type": "pq", "text": "To ask about grants.", "expected_team_slug": "grants"}
    return json.dumps(case | overrides)


def test_reads_one_case_per_line():
    cases = parse_eval_cases(line(case_id="a") + "\n" + line(case_id="b"))

    assert [case.case_id for case in cases] == ["a", "b"]


def test_optional_fields_default_to_empty():
    case = parse_eval_cases(line())[0]

    assert (case.labelled_by, case.labelled_at, case.notes) == (None, None, "")


def test_reads_provenance_fields():
    case = parse_eval_cases(line(labelled_by="jane", labelled_at="2026-12-21", notes="Close call."))[0]

    assert case.labelled_by == "jane"
    assert case.labelled_at == date(2026, 12, 21)
    assert case.notes == "Close call."


def test_null_means_no_team_should_match():
    assert parse_eval_cases(line(expected_team_slug=None))[0].expected_team_slug is None


def test_missing_expected_team_slug_is_an_error():
    case = {"case_id": "c1", "input_type": "pq", "text": "Hello"}

    with pytest.raises(EvalFileError, match="line 1: expected_team_slug"):
        parse_eval_cases(json.dumps(case))


def test_input_type_is_required():
    case = {"case_id": "c1", "text": "Hello", "expected_team_slug": None}

    with pytest.raises(EvalFileError, match="line 1: input_type"):
        parse_eval_cases(json.dumps(case))


def test_blank_lines_are_skipped_and_line_numbers_count_them():
    text = line(case_id="a") + "\n\n" + line(case_id="b", input_type="tweet")

    with pytest.raises(EvalFileError, match="line 3: input_type"):
        parse_eval_cases(text)


def test_every_problem_is_reported_at_once():
    text = "\n".join([line(case_id="a"), "not json", line(case_id="a"), line(case_id="b", text="")])

    with pytest.raises(EvalFileError) as error:
        parse_eval_cases(text)

    message = str(error.value)
    assert "line 2:" in message
    assert "line 3: duplicate case_id 'a' (first used on line 1)" in message
    assert "line 4: text" in message


def test_unknown_fields_are_rejected():
    with pytest.raises(EvalFileError, match="expected_team"):
        parse_eval_cases(line(expected_team="grants"))


def test_an_empty_file_is_an_error():
    with pytest.raises(EvalFileError, match="no cases found"):
        parse_eval_cases("\n\n")
