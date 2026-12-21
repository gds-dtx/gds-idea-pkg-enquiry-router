"""The example files are valid, so the README and script keep working."""

from pathlib import Path

from enquiry_router import AddressBook

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_example_address_book_is_valid():
    book = AddressBook.model_validate_json((EXAMPLES / "address_book.json").read_text())

    assert len(book.entries) >= 8
    assert book.organisation and "fictional" in book.organisation
