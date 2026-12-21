"""Tests for the router, using pydantic-ai's fake models so nothing calls an LLM."""

import asyncio

import pytest
from pydantic_ai.messages import ModelRequest, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from enquiry_router.models import AddressBook, AddressBookEntry, Enquiry
from enquiry_router.router import (
    DEFAULT_MODEL,
    MODEL_ENV_VAR,
    EnquiryRouter,
    RouterError,
    build_output_model,
    resolve_model,
)

BOOK = AddressBook(
    entries=[
        AddressBookEntry(team_slug="grants", team="Grants Team", topics="Grant funding for arts bodies"),
        AddressBookEntry(team_slug="media", team="Media Team", topics="Broadcasting and press"),
    ]
)
ENQUIRY = Enquiry(input_type="pq", reference="UIN-98765", text="To ask about arts funding.")


def answer(team_slug: str, reasoning: str = "Because of the topics."):
    """A fake model that always gives the same answer, and records what it was sent."""
    seen: list[tuple[list, AgentInfo]] = []

    def respond(messages, info: AgentInfo) -> ModelResponse:
        seen.append((messages, info))
        args = {"reasoning": reasoning, "team_slug": team_slug}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    return FunctionModel(respond), seen


def route(model, enquiry: Enquiry = ENQUIRY, **kwargs):
    return asyncio.run(EnquiryRouter(BOOK, model, **kwargs).route(enquiry))


def test_output_model_only_allows_the_books_slugs_and_no_match():
    schema = build_output_model(BOOK).model_json_schema()

    assert schema["properties"]["team_slug"]["enum"] == ["grants", "media", "no_match"]


def test_output_model_asks_for_reasoning_before_the_team():
    schema = build_output_model(BOOK).model_json_schema()

    assert list(schema["properties"]) == ["reasoning", "team_slug"]


def test_routes_to_a_team_and_copies_the_reference():
    model, _ = answer("grants", "It is about arts grants.")

    result = route(model)

    assert result.team_slug == "grants"
    assert result.reasoning == "It is about arts grants."
    assert result.reference == "UIN-98765"


def test_no_match_becomes_none():
    model, _ = answer("no_match", "No team handles this.")

    assert route(model).team_slug is None


def test_model_is_given_the_address_book_and_the_text_but_not_the_reference():
    model, seen = answer("grants")

    route(model)

    messages, info = seen[0]
    assert "[grants]" in info.instructions
    assert "[media]" in info.instructions
    sent = [
        part.content
        for m in messages
        if isinstance(m, ModelRequest)
        for part in m.parts
        if isinstance(part, UserPromptPart)
    ]
    assert sent == ["Route this enquiry:\n\nTo ask about arts funding."]
    assert "UIN-98765" not in info.instructions


def test_an_unknown_slug_is_retried():
    answers = iter(["made-up-team", "media"])
    calls = []

    def respond(messages, info: AgentInfo) -> ModelResponse:
        calls.append(1)
        args = {"reasoning": "Reason.", "team_slug": next(answers)}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    result = route(FunctionModel(respond))

    assert result.team_slug == "media"
    assert len(calls) == 2


def test_an_unknown_slug_every_time_raises_router_error():
    model, seen = answer("made-up-team")

    with pytest.raises(RouterError, match="UIN-98765"):
        route(model, retries=2)

    assert len(seen) == 3


def test_model_defaults_to_the_bedrock_model(monkeypatch):
    monkeypatch.delenv(MODEL_ENV_VAR, raising=False)

    assert resolve_model() == DEFAULT_MODEL
    assert DEFAULT_MODEL.startswith("bedrock:")


def test_environment_variable_overrides_the_default(monkeypatch):
    monkeypatch.setenv(MODEL_ENV_VAR, "bedrock:eu.example-model")

    assert resolve_model() == "bedrock:eu.example-model"


def test_blank_environment_variable_is_ignored(monkeypatch):
    monkeypatch.setenv(MODEL_ENV_VAR, "")

    assert resolve_model() == DEFAULT_MODEL


def test_model_argument_overrides_the_environment_variable(monkeypatch):
    monkeypatch.setenv(MODEL_ENV_VAR, "bedrock:eu.example-model")
    model, _ = answer("grants")

    assert resolve_model(model) is model
