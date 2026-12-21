"""Tests for running an evaluation, using fake models so nothing calls an LLM."""

import asyncio
from datetime import UTC

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from enquiry_router.config import RouterConfig
from enquiry_router.eval_cases import EvalCase
from enquiry_router.evaluation import evaluate, hash_address_book, hash_eval_cases
from enquiry_router.models import AddressBook, AddressBookEntry
from enquiry_router.router import EnquiryRouter
from enquiry_router.scoring import EvalReport

BOOK = AddressBook(
    entries=[
        AddressBookEntry(team_slug="grants", team="Grants Team", topics="Grant funding"),
        AddressBookEntry(team_slug="media", team="Media Team", topics="Broadcasting"),
    ]
)


def case(case_id: str, expected: str | None, text: str = "Some text.", **fields) -> EvalCase:
    return EvalCase(case_id=case_id, input_type="pq", text=text, expected_team_slug=expected, **fields)


def user_text(messages) -> str:
    return next(
        p.content for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, UserPromptPart)
    )


def keyword_model(calls: list[str] | None = None) -> FunctionModel:
    """Answers `grants` if the text mentions grants, `media` if it mentions media, otherwise no_match."""

    def respond(messages, info: AgentInfo) -> ModelResponse:
        text = user_text(messages)
        if calls is not None:
            calls.append(text)
        slug = "grants" if "grants" in text else "media" if "media" in text else "no_match"
        args = {"reasoning": "Keyword.", "team_slug": slug}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    return FunctionModel(respond)


def run(model, cases, config: RouterConfig | None = None, **kwargs) -> EvalReport:
    router = EnquiryRouter(BOOK, config)

    async def go() -> EvalReport:
        with router.agent.override(model=model):
            return await evaluate(router, cases, **kwargs)

    return asyncio.run(go())


def test_every_case_is_routed_and_scored():
    cases = [case("a", "grants", "About grants."), case("b", "media", "About media."), case("c", None, "Weather.")]

    report = run(keyword_model(), cases)

    assert report.overall.correct == 3
    assert [outcome.case_id for outcome in report.outcomes] == ["a", "b", "c"]


def test_wrong_answers_are_scored_wrong():
    report = run(keyword_model(), [case("a", "media", "About grants.")])

    assert report.outcomes[0].status == "wrong"
    assert report.outcomes[0].predicted_team_slug == "grants"


def test_cases_with_a_stale_label_are_not_routed():
    calls: list[str] = []
    cases = [case("a", "grants", "About grants."), case("b", "old-team", "Stale label.")]

    report = run(keyword_model(calls), cases)

    assert len(calls) == 1
    assert [outcome.status for outcome in report.outcomes] == ["correct", "excluded"]


def test_a_router_error_is_scored_as_an_error_and_the_run_carries_on():
    def respond(messages, info: AgentInfo) -> ModelResponse:
        slug = "made-up-team" if "bad" in user_text(messages) else "grants"
        args = {"reasoning": "Reason.", "team_slug": slug}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    cases = [case("a", "grants", "good"), case("b", "grants", "bad")]

    report = run(FunctionModel(respond), cases, RouterConfig(retries=0))

    assert [outcome.status for outcome in report.outcomes] == ["correct", "error"]


def test_any_other_error_stops_the_run_and_is_raised_as_it_is():
    def respond(messages, info: AgentInfo) -> ModelResponse:
        raise PermissionError("no credentials")

    with pytest.raises(PermissionError, match="no credentials"):
        run(FunctionModel(respond), [case("a", "grants"), case("b", "grants")])


def test_no_more_than_the_concurrency_limit_run_at_once():
    active = 0
    most = 0

    async def respond(messages, info: AgentInfo) -> ModelResponse:
        nonlocal active, most
        active += 1
        most = max(most, active)
        await asyncio.sleep(0.01)
        active -= 1
        args = {"reasoning": "Reason.", "team_slug": "grants"}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    run(FunctionModel(respond), [case(f"c{n}", "grants") for n in range(8)], concurrency=3)

    assert most == 3


def test_the_case_id_is_used_as_the_enquiry_reference():
    def respond(messages, info: AgentInfo) -> ModelResponse:
        args = {"reasoning": "Reason.", "team_slug": "made-up-team"}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    report = run(FunctionModel(respond), [case("pq-001", "grants")], RouterConfig(retries=0))

    assert "enquiry pq-001" in report.outcomes[0].detail


def test_concurrency_below_one_is_rejected():
    with pytest.raises(ValueError, match="concurrency"):
        run(keyword_model(), [case("a", "grants")], concurrency=0)


def test_duplicate_case_ids_are_rejected():
    with pytest.raises(ValueError, match="duplicate case_id: a"):
        run(keyword_model(), [case("a", "grants"), case("a", "media")])


def test_the_report_records_how_it_was_run():
    config = RouterConfig(model_id="eu.example-model", region="eu-west-1", retries=2)

    report = run(keyword_model(), [case("a", "grants", "About grants.")], config, run_by="jane")

    details = report.run
    assert details is not None
    assert (details.model_id, details.region, details.retries) == ("eu.example-model", "eu-west-1", 2)
    assert details.run_by == "jane"
    assert details.run_at.tzinfo == UTC
    assert details.address_book_hash == hash_address_book(BOOK)
    assert details.eval_cases_hash == hash_eval_cases([case("a", "grants", "About grants.")])
    assert details.package_version


def test_the_report_survives_being_saved_and_loaded(tmp_path):
    report = run(keyword_model(), [case("a", "grants", "About grants."), case("b", "old-team")])
    path = tmp_path / "report.json"

    report.save(path)

    assert EvalReport.load(path) == report


def test_the_summary_shows_the_run_details_below_the_stale_label_warning():
    report = run(keyword_model(), [case("a", "grants", "About grants."), case("b", "old-team")])

    summary = report.summary()

    assert summary.index("WARNING") < summary.index("Run:") < summary.index("Overall")
    assert "address book sha256:" in summary


def test_address_book_hash_changes_when_a_team_changes():
    changed = AddressBook(
        entries=[
            AddressBookEntry(team_slug="grants", team="Grants Team", topics="Different topics"),
            BOOK.entries[1],
        ]
    )

    assert hash_address_book(changed) != hash_address_book(BOOK)
    assert hash_address_book(BOOK) == hash_address_book(BOOK)


def test_eval_cases_hash_ignores_order_and_notes_but_not_labels_or_text():
    a, b = case("a", "grants", "One."), case("b", "media", "Two.")

    assert hash_eval_cases([a, b]) == hash_eval_cases([b, a])
    assert hash_eval_cases([a, b]) == hash_eval_cases([case("a", "grants", "One.", notes="Changed note."), b])
    assert hash_eval_cases([a, b]) != hash_eval_cases([case("a", "media", "One."), b])
    assert hash_eval_cases([a, b]) != hash_eval_cases([case("a", "grants", "Edited."), b])
