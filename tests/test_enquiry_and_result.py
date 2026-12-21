"""Tests for the enquiry and routing result models."""

import pytest
from pydantic import ValidationError

from enquiry_router.models import Enquiry, RoutingResult


def test_enquiry_takes_type_reference_and_text():
    enquiry = Enquiry(input_type="pq", reference="12345", text="To ask the Secretary of State about grants.")

    assert enquiry.reference == "12345"


@pytest.mark.parametrize("input_type", ["pq", "correspondence"])
def test_enquiry_accepts_known_input_types(input_type):
    assert Enquiry(input_type=input_type, reference="1", text="Hello").input_type == input_type


def test_enquiry_rejects_unknown_input_type():
    with pytest.raises(ValidationError):
        Enquiry(input_type="tweet", reference="1", text="Hello")


@pytest.mark.parametrize("field", ["reference", "text"])
def test_enquiry_rejects_blank_fields(field):
    values = {"input_type": "pq", "reference": "1", "text": "Hello"} | {field: "  "}

    with pytest.raises(ValidationError):
        Enquiry(**values)


def test_result_with_a_team():
    result = RoutingResult(reference="1", team_slug="grants", reasoning="About grant funding.")

    assert result.team_slug == "grants"


def test_result_allows_no_team():
    result = RoutingResult(reference="1", team_slug=None, reasoning="No team handles this.")

    assert result.team_slug is None


def test_result_needs_a_team_slug_value():
    with pytest.raises(ValidationError):
        RoutingResult(reference="1", reasoning="Missing the slug entirely.")


def test_result_rejects_no_match_string():
    with pytest.raises(ValidationError):
        RoutingResult(reference="1", team_slug="no_match", reasoning="Should be None instead.")


def test_result_needs_reasoning():
    with pytest.raises(ValidationError):
        RoutingResult(reference="1", team_slug="grants", reasoning="")
