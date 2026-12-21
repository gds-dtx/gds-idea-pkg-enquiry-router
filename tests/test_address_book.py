"""Tests for the address book models."""

import pytest
from pydantic import ValidationError

from enquiry_router.models import NO_MATCH, AddressBook, AddressBookEntry


def make_entry(**overrides) -> dict:
    entry = {"team_slug": "grants", "team": "Grants Team", "topics": "Grant funding for arts bodies"}
    return entry | overrides


def test_entry_needs_only_slug_team_and_topics():
    entry = AddressBookEntry(**make_entry())

    assert entry.keywords == []
    assert entry.not_covered is None
    assert entry.hierarchy == []


def test_entry_accepts_optional_fields():
    entry = AddressBookEntry(
        **make_entry(keywords=["lottery", "arts council"], not_covered="Sports grants", hierarchy=["Culture", "Arts"])
    )

    assert entry.keywords == ["lottery", "arts council"]
    assert entry.not_covered == "Sports grants"
    assert entry.hierarchy == ["Culture", "Arts"]


@pytest.mark.parametrize("slug", ["Grants", "grants team", "grants_team", "-grants", "grants-", "grants--team", ""])
def test_entry_rejects_badly_formed_slug(slug):
    with pytest.raises(ValidationError):
        AddressBookEntry(**make_entry(team_slug=slug))


@pytest.mark.parametrize("slug", ["grants", "grants-team", "team-2", "a"])
def test_entry_accepts_well_formed_slug(slug):
    assert AddressBookEntry(**make_entry(team_slug=slug)).team_slug == slug


def test_entry_cannot_use_the_no_match_option_as_a_slug():
    with pytest.raises(ValidationError):
        AddressBookEntry(**make_entry(team_slug=NO_MATCH))


@pytest.mark.parametrize("field", ["team", "topics"])
@pytest.mark.parametrize("value", ["", "   "])
def test_entry_rejects_blank_required_text(field, value):
    with pytest.raises(ValidationError):
        AddressBookEntry(**make_entry(**{field: value}))


def test_entry_rejects_unknown_fields():
    with pytest.raises(ValidationError, match="misdirected_topics"):
        AddressBookEntry(**make_entry(misdirected_topics="Sports grants"))


def test_book_needs_at_least_one_entry():
    with pytest.raises(ValidationError):
        AddressBook(entries=[])


def test_book_rejects_duplicate_slugs():
    entries = [make_entry(), make_entry(team="Other Team")]

    with pytest.raises(ValidationError, match="duplicate team_slug: grants"):
        AddressBook(entries=entries)


def test_book_accepts_distinct_slugs():
    book = AddressBook(
        organisation="Example Department",
        entries=[make_entry(), make_entry(team_slug="media", team="Media Team")],
    )

    assert [entry.team_slug for entry in book.entries] == ["grants", "media"]


def test_book_rejects_unsupported_schema_version():
    with pytest.raises(ValidationError):
        AddressBook(schema_version=2, entries=[make_entry()])
