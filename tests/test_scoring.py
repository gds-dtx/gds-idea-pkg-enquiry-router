"""Tests for scoring results against eval cases."""

import logging

import pytest

from enquiry_router.eval_cases import EvalCase
from enquiry_router.models import AddressBook, AddressBookEntry, RoutingResult
from enquiry_router.router import RouterError
from enquiry_router.scoring import score_results

BOOK = AddressBook(
    entries=[
        AddressBookEntry(team_slug="grants", team="Grants Team", topics="Grant funding"),
        AddressBookEntry(team_slug="media", team="Media Team", topics="Broadcasting"),
    ]
)


def case(case_id: str, expected: str | None, input_type: str = "pq") -> EvalCase:
    return EvalCase(case_id=case_id, input_type=input_type, text="Some text.", expected_team_slug=expected)


def result(case_id: str, team_slug: str | None) -> RoutingResult:
    return RoutingResult(reference=case_id, team_slug=team_slug, reasoning="Because.")


def test_correct_and_wrong_answers_are_counted():
    cases = [case("a", "grants"), case("b", "media")]

    report = score_results(cases, {"a": result("a", "grants"), "b": result("b", "grants")}, BOOK)

    assert (report.overall.correct, report.overall.wrong) == (1, 1)
    assert report.overall.accuracy == 0.5
    assert [outcome.status for outcome in report.outcomes] == ["correct", "wrong"]


def test_no_match_is_correct_when_no_team_was_expected():
    report = score_results([case("a", None)], {"a": result("a", None)}, BOOK)

    assert report.outcomes[0].status == "correct"


def test_a_team_is_wrong_when_no_match_was_expected():
    report = score_results([case("a", None)], {"a": result("a", "grants")}, BOOK)

    assert report.outcomes[0].status == "wrong"


def test_no_match_is_wrong_when_a_team_was_expected():
    report = score_results([case("a", "grants")], {"a": result("a", None)}, BOOK)

    assert report.outcomes[0].status == "wrong"


def test_router_errors_count_against_the_score():
    cases = [case("a", "grants"), case("b", "media")]
    results = {"a": result("a", "grants"), "b": RouterError("No valid answer for enquiry b")}

    report = score_results(cases, results, BOOK)

    assert report.overall.errors == 1
    assert report.overall.accuracy == 0.5
    assert report.outcomes[1].detail == "No valid answer for enquiry b"


def test_a_missing_result_is_an_error():
    report = score_results([case("a", "grants")], {}, BOOK)

    assert report.outcomes[0].status == "error"
    assert report.outcomes[0].detail == "no result recorded"


def test_a_label_not_in_the_address_book_is_excluded_not_scored():
    cases = [case("a", "grants"), case("b", "old-team")]
    results = {"a": result("a", "grants"), "b": result("b", "media")}

    report = score_results(cases, results, BOOK)

    assert report.overall.excluded == 1
    assert report.overall.scored == 1
    assert report.overall.accuracy == 1.0
    assert [outcome.case_id for outcome in report.stale_labels] == ["b"]
    assert report.stale_labels[0].detail == "label 'old-team' is not in the address book"


def test_stale_labels_are_logged_as_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        score_results([case("stale-case", "old-team")], {}, BOOK)

    assert "stale-case" in caplog.text
    assert "not scored" in caplog.text


def test_scores_are_split_by_input_type():
    cases = [case("a", "grants"), case("b", "grants", "correspondence"), case("c", "media", "correspondence")]
    results = {"a": result("a", "grants"), "b": result("b", "media"), "c": result("c", "media")}

    report = score_results(cases, results, BOOK)

    assert report.by_input_type["pq"].accuracy == 1.0
    assert report.by_input_type["correspondence"].accuracy == 0.5
    assert report.overall.scored == 3


def test_accuracy_is_none_when_nothing_was_scored():
    report = score_results([case("a", "old-team")], {}, BOOK)

    assert report.overall.accuracy is None


def test_results_for_unknown_case_ids_are_rejected():
    with pytest.raises(ValueError, match="unknown case ids: z"):
        score_results([case("a", "grants")], {"z": result("z", "grants")}, BOOK)


def test_summary_puts_the_stale_label_warning_first():
    cases = [case("a", "grants"), case("b", "old-team")]

    summary = score_results(cases, {"a": result("a", "media")}, BOOK).summary()

    lines = summary.splitlines()
    assert lines[0].startswith("!!!")
    assert "WARNING: 1 of 2 cases were NOT scored" in lines[1]
    assert "  b: label 'old-team' is not in the address book" in summary
    assert summary.index("WARNING") < summary.index("Overall")


def test_summary_lists_what_was_not_routed_correctly():
    cases = [case("a", "grants"), case("b", None)]

    summary = score_results(cases, {"a": result("a", "media"), "b": RouterError("boom")}, BOOK).summary()

    assert "Overall: 0.0% (0/2 scored, 1 errors, 0 excluded)" in summary
    assert "  a: expected grants, got media" in summary
    assert "  b: expected no_match, error: boom" in summary
    assert "WARNING" not in summary
