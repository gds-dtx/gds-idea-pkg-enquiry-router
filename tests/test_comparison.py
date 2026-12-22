"""Tests for comparing two evaluation reports."""

from datetime import UTC, datetime

from enquiry_router.comparison import _COMPARED_RUN_FIELDS, compare
from enquiry_router.eval_cases import EvalCase
from enquiry_router.models import AddressBook, AddressBookEntry, RoutingResult
from enquiry_router.router import RouterError
from enquiry_router.scoring import EvalReport, RunDetails, score_results

BOOK = AddressBook(
    entries=[
        AddressBookEntry(team_slug="grants", team="Grants Team", topics="Grant funding"),
        AddressBookEntry(team_slug="media", team="Media Team", topics="Broadcasting"),
    ]
)


def case(case_id: str, expected: str | None, input_type: str = "pq") -> EvalCase:
    return EvalCase(case_id=case_id, input_type=input_type, text="Some text.", expected_team_slug=expected)


def result(case_id: str, slug: str | None) -> RoutingResult:
    return RoutingResult(reference=case_id, team_slug=slug, reasoning="Because.")


def details(**overrides) -> RunDetails:
    values = {
        "package_version": "0.2.0",
        "model_id": "model-a",
        "region": "eu-west-2",
        "retries": 3,
        "address_book_hash": "sha256:" + "a" * 64,
        "eval_cases_hash": "sha256:" + "c" * 64,
        "run_at": datetime(2026, 12, 21, tzinfo=UTC),
    }
    return RunDetails(**(values | overrides))


def report(cases, answers: dict[str, RoutingResult | RouterError], run: RunDetails | None = None) -> EvalReport:
    scored = score_results(cases, answers, BOOK)
    return scored.model_copy(update={"run": run or details()})


CASES = [case("a", "grants"), case("b", "media"), case("c", "grants", "correspondence"), case("d", None)]


def baseline_report() -> EvalReport:
    answers = {
        "a": result("a", "grants"),
        "b": result("b", "grants"),
        "c": result("c", "media"),
        "d": result("d", None),
    }
    return report(CASES, answers)


def test_identical_reports_have_no_changes_warnings_or_differences():
    comparison = compare(baseline_report(), baseline_report())

    assert comparison.changes == []
    assert comparison.warnings == []
    assert comparison.differences == []
    assert comparison.overall.change == 0
    assert "same model, settings, address book and eval cases" in comparison.summary()


def test_cases_that_got_fixed_and_broke_are_listed():
    answers = {"a": result("a", "media"), "b": result("b", "media"), "c": result("c", "media"), "d": result("d", None)}

    comparison = compare(baseline_report(), report(CASES, answers))

    assert [change.case_id for change in comparison.changes_of("fixed")] == ["b"]
    assert [change.case_id for change in comparison.changes_of("broke")] == ["a"]
    assert comparison.changes_of("still_wrong_different") == []


def test_scores_change_overall_and_per_input_type():
    answers = {
        "a": result("a", "grants"),
        "b": result("b", "media"),
        "c": result("c", "grants"),
        "d": result("d", None),
    }

    comparison = compare(baseline_report(), report(CASES, answers))

    assert (comparison.overall.baseline_correct, comparison.overall.candidate_correct) == (2, 4)
    assert comparison.overall.change == 0.5
    assert comparison.by_input_type["pq"].change == 1 / 3
    assert comparison.by_input_type["correspondence"].change == 1.0


def test_a_wrong_case_answered_differently_is_noted_but_not_fixed_or_broken():
    answers = {"a": result("a", "grants"), "b": result("b", None), "c": result("c", "media"), "d": result("d", None)}

    comparison = compare(baseline_report(), report(CASES, answers))

    assert [change.case_id for change in comparison.changes] == ["b"]
    assert comparison.changes[0].kind == "still_wrong_different"
    assert comparison.overall.change == 0


def test_an_error_that_becomes_correct_is_fixed_and_correct_that_becomes_an_error_is_broke():
    before = report(
        CASES, {"a": RouterError("boom"), "b": result("b", "media"), "c": result("c", "grants"), "d": result("d", None)}
    )
    after = report(
        CASES,
        {"a": result("a", "grants"), "b": RouterError("boom"), "c": result("c", "grants"), "d": result("d", None)},
    )

    comparison = compare(before, after)

    assert [change.case_id for change in comparison.changes_of("fixed")] == ["a"]
    assert [change.case_id for change in comparison.changes_of("broke")] == ["b"]
    assert "b: expected media, was media, now error" in comparison.summary()


def test_what_differs_between_the_runs_is_listed_but_not_who_or_when():
    candidate = baseline_report().model_copy(
        update={"run": details(model_id="model-b", address_book_hash="sha256:" + "b" * 64, run_by="someone")}
    )

    comparison = compare(baseline_report(), candidate)

    assert comparison.differences == [
        "model_id: model-a -> model-b",
        f"address_book_hash: sha256:{'a' * 12} -> sha256:{'b' * 12}",
    ]
    assert comparison.warnings == []


def test_different_eval_cases_give_a_warning_at_the_top_of_the_summary():
    candidate = baseline_report().model_copy(update={"run": details(eval_cases_hash="sha256:" + "d" * 64)})

    comparison = compare(baseline_report(), candidate)

    assert "eval cases are different" in comparison.warnings[0]
    summary = comparison.summary()
    assert summary.startswith("!" * 70)
    assert summary.index("WARNING") < summary.index("Overall")


def test_cases_in_only_one_report_are_left_out_of_the_scores_and_warned_about():
    more_cases = [*CASES, case("e", "media")]
    answers = {
        "a": result("a", "grants"),
        "b": result("b", "grants"),
        "c": result("c", "media"),
        "d": result("d", None),
        "e": result("e", "media"),
    }
    candidate = report(more_cases, answers, details(eval_cases_hash="sha256:" + "d" * 64))

    comparison = compare(baseline_report(), candidate)

    assert comparison.only_in_candidate == ["e"]
    assert comparison.only_in_baseline == []
    assert comparison.overall.compared == 4
    assert any("only in the baseline report and 1 only in the candidate" in warning for warning in comparison.warnings)


def test_a_case_with_a_different_label_is_not_compared_and_is_warned_about():
    relabelled = [case("a", "media"), *CASES[1:]]
    answers = {
        "a": result("a", "grants"),
        "b": result("b", "grants"),
        "c": result("c", "media"),
        "d": result("d", None),
    }

    comparison = compare(baseline_report(), report(relabelled, answers))

    assert comparison.not_comparable == {"a": "the label changed from grants to media"}
    assert comparison.overall.compared == 3
    assert any("1 cases have a different label" in warning for warning in comparison.warnings)


def test_a_stale_label_in_one_report_is_not_compared():
    without_grants = AddressBook(entries=[BOOK.entries[1]])
    answers = {"b": result("b", "media"), "c": result("c", "media"), "d": result("d", None)}
    stale = score_results(CASES, answers, without_grants).model_copy(update={"run": details()})

    comparison = compare(baseline_report(), stale)

    assert comparison.not_comparable["a"] == "the label is not in the candidate address book"
    assert "c" in comparison.not_comparable  # also labelled grants
    assert comparison.warnings == ["2 cases were not compared because their label is not in an address book."]


def test_a_report_without_run_details_gives_a_warning():
    bare = score_results(CASES, {}, BOOK)

    comparison = compare(baseline_report(), bare)

    assert "no run details" in comparison.warnings[0]


def test_nothing_to_compare_gives_no_accuracy():
    other = [case("z", "grants")]
    candidate = report(other, {"z": result("z", "grants")})

    comparison = compare(baseline_report(), candidate)

    assert comparison.overall.change is None
    assert "Overall: nothing to compare" in comparison.summary()


def test_summary_shows_scores_and_the_cases_that_moved():
    answers = {"a": result("a", "media"), "b": result("b", "media"), "c": result("c", "media"), "d": result("d", None)}

    summary = compare(baseline_report(), report(CASES, answers)).summary()

    assert "Overall: 50.0% -> 50.0% (+0.0 points, 4 cases compared)" in summary
    assert "Fixed (wrong before, correct now): 1" in summary
    assert "  b: expected media, was grants, now media" in summary
    assert "Broke (correct before, wrong now): 1" in summary
    assert "  a: expected grants, was grants, now media" in summary


def test_every_run_detail_is_either_compared_or_deliberately_ignored():
    ignored = {"run_at", "run_by"}

    assert set(RunDetails.model_fields) == set(_COMPARED_RUN_FIELDS) | ignored


def test_the_summary_lists_the_cases_that_are_only_in_one_report():
    more_cases = [*CASES, case("e", "media")]
    answers = {
        "a": result("a", "grants"),
        "b": result("b", "grants"),
        "c": result("c", "media"),
        "d": result("d", None),
        "e": result("e", "media"),
    }
    candidate = report(more_cases, answers)

    summary = compare(baseline_report(), candidate).summary()

    assert "Only in the candidate report: e" in summary
    assert "Only in the baseline report" not in summary


def test_a_drop_in_quality_is_called_out_loudly_at_the_top():
    answers = {
        "a": result("a", "media"),
        "b": result("b", "grants"),
        "c": result("c", "media"),
        "d": result("d", "grants"),
    }
    before = report(
        CASES,
        {"a": result("a", "grants"), "b": result("b", "media"), "c": result("c", "grants"), "d": result("d", None)},
    )

    comparison = compare(before, report(CASES, answers))
    summary = comparison.summary()

    assert comparison.quality_went_down
    assert summary.startswith("!" * 70)
    assert "QUALITY WENT DOWN: accuracy 100.0% -> 0.0% (-100.0 points). 4 cases broke, 0 fixed." in summary


def test_the_quality_warning_comes_after_other_warnings_and_before_the_scores():
    candidate = report(CASES, {"a": result("a", "media")}, details(eval_cases_hash="sha256:" + "d" * 64))
    before = report(CASES, {"a": result("a", "grants")})

    summary = compare(before, candidate).summary()

    assert summary.index("WARNING") < summary.index("QUALITY WENT DOWN") < summary.index("Overall")


def test_a_rise_in_accuracy_with_a_broken_case_is_noted_but_not_called_a_drop():
    # baseline gets a, d right; candidate gets b, c, d right but breaks a
    answers = {"a": result("a", "media"), "b": result("b", "media"), "c": result("c", "grants"), "d": result("d", None)}

    comparison = compare(baseline_report(), report(CASES, answers))
    summary = comparison.summary()

    assert not comparison.quality_went_down
    assert "QUALITY WENT DOWN" not in summary
    assert "Accuracy is up (50.0% -> 75.0%), but 1 previously correct case is now wrong (listed below)." in summary


def test_an_improvement_with_nothing_broken_is_a_one_line_result():
    answers = {
        "a": result("a", "grants"),
        "b": result("b", "media"),
        "c": result("c", "grants"),
        "d": result("d", None),
    }

    summary = compare(baseline_report(), report(CASES, answers)).summary()

    assert "Accuracy is up (50.0% -> 100.0%). 2 cases fixed, none broke." in summary
    assert "QUALITY WENT DOWN" not in summary


def test_identical_reports_say_accuracy_is_unchanged():
    summary = compare(baseline_report(), baseline_report()).summary()

    assert "Accuracy is unchanged (50.0% -> 50.0%). 0 cases fixed, none broke." in summary


def test_nothing_compared_gives_no_verdict():
    other = report([case("z", "grants")], {"z": result("z", "grants")})

    comparison = compare(baseline_report(), other)

    assert not comparison.quality_went_down
    assert "Accuracy is" not in comparison.summary()


def test_counts_of_one_are_singular_everywhere_in_the_verdict():
    before = report([case("a", "grants")], {"a": result("a", "media")})
    after = report([case("a", "grants")], {"a": result("a", "grants")})

    assert "Accuracy is up (0.0% -> 100.0%). 1 case fixed, none broke." in compare(before, after).summary()
    assert "1 case broke, 0 fixed." in compare(after, before).summary()
