"""Tests for the prompt text."""

from enquiry_router.deps import RouterDeps
from enquiry_router.models import NO_MATCH, AddressBook, AddressBookEntry, Enquiry
from enquiry_router.prompts import render_address_book, render_enquiry, render_entry, render_instructions

GRANTS = AddressBookEntry(
    team_slug="grants",
    team="Grants Team",
    topics="Grant funding for arts bodies",
    keywords=["lottery", "arts council"],
    not_covered="Sports grants",
    hierarchy=["Culture", "Arts"],
)
MEDIA = AddressBookEntry(team_slug="media", team="Media Team", topics="Broadcasting and press")
BOOK = AddressBook(organisation="Example Department", entries=[GRANTS, MEDIA])


def test_entry_shows_every_field():
    assert render_entry(GRANTS) == (
        "## Grants Team [grants]\n"
        "Culture > Arts\n"
        "Handles: Grant funding for arts bodies\n"
        "Keywords: lottery, arts council\n"
        "Not covered here: Sports grants"
    )


def test_entry_leaves_out_empty_optional_fields():
    assert render_entry(MEDIA) == "## Media Team [media]\nHandles: Broadcasting and press"


def test_address_book_lists_teams_in_order_under_the_organisation():
    assert render_address_book(BOOK) == (
        "# Address book\nOrganisation: Example Department\n\n" + render_entry(GRANTS) + "\n\n" + render_entry(MEDIA)
    )


def test_address_book_without_organisation_has_no_organisation_line():
    book = AddressBook(entries=[MEDIA])

    assert "Organisation" not in render_address_book(book)


def test_instructions_include_every_slug_and_the_no_match_option():
    text = render_instructions(RouterDeps(address_book=BOOK, input_type="pq"))

    assert "[grants]" in text
    assert "[media]" in text
    assert NO_MATCH in text


def test_instructions_name_the_kind_of_enquiry():
    text = render_instructions(RouterDeps(address_book=BOOK, input_type="pq"))

    assert "The enquiry will be a parliamentary question." in text


def test_instructions_end_with_the_address_book():
    text = render_instructions(RouterDeps(address_book=BOOK, input_type="pq"))

    assert text.endswith(render_address_book(BOOK) + "\n")


def test_enquiry_prompt_has_the_text_but_not_the_reference():
    enquiry = Enquiry(input_type="pq", reference="UIN-98765", text="To ask about arts funding.")

    prompt = render_enquiry(enquiry)

    assert prompt == "Route this parliamentary question:\n\nTo ask about arts funding."
    assert "UIN-98765" not in prompt
