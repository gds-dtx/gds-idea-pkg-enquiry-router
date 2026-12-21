"""Tests for the router config."""

import pytest
from pydantic import ValidationError
from pydantic_ai.models.bedrock import BedrockConverseModel

from enquiry_router.config import RouterConfig
from enquiry_router.models import AddressBook, AddressBookEntry
from enquiry_router.router import EnquiryRouter

BOOK = AddressBook(entries=[AddressBookEntry(team_slug="grants", team="Grants Team", topics="Grant funding")])


@pytest.fixture(autouse=True)
def no_router_env(monkeypatch):
    for name in ("MODEL_ID", "REGION", "RETRIES"):
        monkeypatch.delenv(f"ENQUIRY_ROUTER_{name}", raising=False)


def test_defaults():
    config = RouterConfig()

    assert config.model_id == "eu.anthropic.claude-sonnet-5-5"
    assert config.region == "eu-west-2"
    assert config.retries == 3


def test_environment_variables_override_the_defaults(monkeypatch):
    monkeypatch.setenv("ENQUIRY_ROUTER_REGION", "eu-west-1")
    monkeypatch.setenv("ENQUIRY_ROUTER_RETRIES", "5")

    config = RouterConfig()

    assert (config.region, config.retries) == ("eu-west-1", 5)


def test_arguments_override_environment_variables(monkeypatch):
    monkeypatch.setenv("ENQUIRY_ROUTER_REGION", "eu-west-1")

    assert RouterConfig(region="us-east-1").region == "us-east-1"


def test_blank_values_are_rejected(monkeypatch):
    monkeypatch.setenv("ENQUIRY_ROUTER_MODEL_ID", "")

    with pytest.raises(ValidationError):
        RouterConfig()


@pytest.mark.parametrize("retries", [-1, 11, 1000])
def test_retries_outside_the_allowed_range_are_rejected(retries):
    with pytest.raises(ValidationError):
        RouterConfig(retries=retries)


def test_retries_can_be_zero_or_ten():
    assert RouterConfig(retries=0).retries == 0
    assert RouterConfig(retries=10).retries == 10


def test_config_cannot_be_changed_once_made():
    with pytest.raises(ValidationError):
        RouterConfig().region = "eu-west-1"


def test_router_builds_a_bedrock_model_from_the_config():
    router = EnquiryRouter(BOOK, RouterConfig(model_id="eu.example-model", region="eu-west-1"))

    model = router.agent.model
    assert isinstance(model, BedrockConverseModel)
    assert model.model_name == "eu.example-model"
    assert model.client.meta.region_name == "eu-west-1"


def test_router_uses_the_default_config_when_none_is_given():
    router = EnquiryRouter(BOOK)

    assert router.agent.model.client.meta.region_name == "eu-west-2"
