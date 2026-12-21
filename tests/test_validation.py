"""Tests for validating address book data from JSON and CSV."""

import csv
import json
from pathlib import Path

import pytest

from enquiry_router import AddressBook, Problem, validate_address_book
from enquiry_router.validation import (
    validate_address_book_csv,
    validate_address_book_file,
    validate_address_book_json,
)

EXAMPLES = Path(__file__).parent.parent / "examples"


def entry(**overrides) -> dict:
    return {"team_slug": "grants", "team": "Grants Team", "topics": "Grant funding"} | overrides


def problems_of(result) -> list[str]:
    return [str(problem) for problem in result.problems]


# ---- parsed data and JSON ----


def test_a_valid_book_is_returned():
    result = validate_address_book(
        {"organisation": "Example", "entries": [entry(), entry(team_slug="media", team="Media")]}
    )

    assert result.ok
    assert result.address_book is not None
    assert [e.team_slug for e in result.address_book.entries] == ["grants", "media"]
    assert result.summary() == "OK: 2 teams."


def test_a_plain_list_of_entries_is_accepted():
    assert validate_address_book([entry()]).ok


def test_every_problem_is_reported_with_the_entry_it_belongs_to():
    data = [
        entry(),
        {"team": "No Slug", "topics": "Something"},
        entry(team_slug="media", topics=""),
        entry(team_slug="Bad Slug"),
    ]

    result = validate_address_book(data)

    assert result.address_book is None
    assert problems_of(result) == [
        "entry 2 (no team_slug): team_slug: Field required",
        "entry 3 (media): topics: String should have at least 1 character",
        "entry 4 (Bad Slug): team_slug: String should match pattern '^[a-z0-9]+(-[a-z0-9]+)*$'",
    ]


def test_duplicate_slugs_name_every_entry_involved():
    result = validate_address_book([entry(), entry(team="Other"), entry(team_slug="media"), entry(team="Third")])

    assert problems_of(result) == ["address book: duplicate team_slug 'grants' in entry 1, entry 2, entry 4"]


def test_a_duplicate_is_still_reported_when_other_fields_are_wrong():
    result = validate_address_book([entry(), entry(topics="")])

    assert any("duplicate team_slug 'grants'" in problem for problem in problems_of(result))
    assert any("entry 2 (grants): topics" in problem for problem in problems_of(result))


def test_an_empty_book_is_a_problem():
    assert problems_of(validate_address_book({"entries": []})) == [
        "address book: there are no teams: it needs at least one"
    ]


@pytest.mark.parametrize("data", ["text", 5, None, {"entries": "no"}, {}])
def test_data_of_the_wrong_shape_is_a_problem_not_an_exception(data):
    result = validate_address_book(data)

    assert not result.ok
    assert result.address_book is None


def test_unknown_book_fields_and_unsupported_versions_are_reported():
    result = validate_address_book({"schema_version": 2, "owner": "me", "entries": [entry()]})

    assert problems_of(result) == [
        "address book: unknown field 'owner'",
        "address book: schema_version 2 is not supported",
    ]


def test_an_entry_that_is_not_an_object_is_a_problem():
    assert problems_of(validate_address_book([entry(), "grants"]))[0].startswith("entry 2 (no team_slug):")


def test_old_field_names_are_called_out():
    result = validate_address_book([entry(misdirected_topics="Sports")])

    assert problems_of(result) == ["entry 1 (grants): misdirected_topics: Extra inputs are not permitted"]


def test_json_text_that_is_not_json_is_a_problem():
    result = validate_address_book_json("{not json")

    assert problems_of(result)[0].startswith("file: not valid JSON")


def test_json_text_is_validated():
    assert validate_address_book_json(json.dumps([entry()])).ok


def test_the_summary_lists_every_problem():
    summary = validate_address_book([entry(team_slug="A"), entry(team="")]).summary()

    assert summary.splitlines()[0] == "2 problems in the address book:"
    assert "  entry 1 (A):" in summary
    assert "  entry 2 (grants):" in summary


def test_the_summary_says_problem_in_the_singular_for_one():
    assert validate_address_book([entry(team="")]).summary().splitlines()[0] == "1 problem in the address book:"


# ---- CSV ----

CSV_HEADER = "team_slug,team,topics,keywords,not_covered,hierarchy\n"


def test_a_valid_csv_is_returned_with_lists_split():
    text = CSV_HEADER + 'grants,Grants Team,Grant funding,"lottery; arts council",Sports grants,Culture;Arts\n'

    result = validate_address_book_csv(text, organisation="Example")

    assert result.ok
    book = result.address_book
    assert book is not None and book.organisation == "Example"
    assert book.entries[0].keywords == ["lottery", "arts council"]
    assert book.entries[0].hierarchy == ["Culture", "Arts"]
    assert book.entries[0].not_covered == "Sports grants"


def test_list_cells_can_be_split_on_new_lines_and_keep_commas():
    text = CSV_HEADER + 'grants,Grants Team,Grant funding,"dormant\nwomen\'s, forever\n",,\n'

    keywords = validate_address_book_csv(text).address_book.entries[0].keywords

    assert keywords == ["dormant", "women's, forever"]


def test_only_the_required_columns_are_needed():
    assert validate_address_book_csv("team_slug,team,topics\ngrants,Grants Team,Funding\n").ok


def test_empty_cells_mean_not_given():
    book = validate_address_book_csv(CSV_HEADER + "grants,Grants Team,Funding,,,\n").address_book

    assert book.entries[0].keywords == []
    assert book.entries[0].not_covered is None


def test_a_byte_order_mark_from_a_spreadsheet_export_is_ignored():
    assert validate_address_book_csv("\ufeffteam_slug,team,topics\ngrants,Grants Team,Funding\n").ok


def test_blank_rows_are_skipped_but_row_numbers_still_count_them():
    text = "team_slug,team,topics\ngrants,Grants Team,Funding\n,,\nmedia,Media Team,\n"

    assert problems_of(validate_address_book_csv(text)) == [
        "row 4 (media): topics: Field required",
    ]


def test_problems_use_spreadsheet_row_numbers_where_the_header_is_row_one():
    text = "team_slug,team,topics\ngrants,Grants Team,Funding\nmedia,,Broadcasting\n"

    assert problems_of(validate_address_book_csv(text)) == ["row 3 (media): team: Field required"]


def test_duplicate_slugs_in_a_csv_name_the_rows():
    text = "team_slug,team,topics\ngrants,A,x\nmedia,B,y\ngrants,C,z\n"

    assert problems_of(validate_address_book_csv(text)) == [
        "address book: duplicate team_slug 'grants' in row 2, row 4"
    ]


def test_unknown_columns_are_reported_by_name():
    text = "team_slug,team,topics,minister_name\ngrants,Grants Team,Funding,Jo Bloggs\n"

    assert problems_of(validate_address_book_csv(text)) == ["header: unknown column 'minister_name'"]


def test_missing_required_columns_are_reported_once_not_once_per_row():
    text = "team,topics\nGrants Team,Funding\nMedia Team,Broadcasting\n"

    assert problems_of(validate_address_book_csv(text)) == ["header: missing column 'team_slug'"]


def test_a_repeated_column_is_reported():
    text = "team_slug,team,topics,team\ngrants,Grants Team,Funding,Again\n"

    assert "header: column 'team' appears more than once" in problems_of(validate_address_book_csv(text))


def test_a_row_with_too_many_cells_is_reported():
    text = "team_slug,team,topics\ngrants,Grants Team,Funding,extra\n"

    assert problems_of(validate_address_book_csv(text)) == ["row 2: has more cells than the header has columns"]


@pytest.mark.parametrize("text", ["", "\n\n", ",,\n"])
def test_a_csv_with_no_header_is_a_problem(text):
    assert problems_of(validate_address_book_csv(text)) == ["file: the file has no header row"]


def test_a_header_only_csv_has_no_teams():
    assert problems_of(validate_address_book_csv("team_slug,team,topics\n")) == [
        "address book: there are no teams: it needs at least one"
    ]


def test_the_old_dcms_format_is_rejected_with_a_clear_list_of_what_to_change():
    text = (
        "group,directorate,deputy_directorate,team,topics,keywords,misdirected_topics,minister_name,entry_id\n"
        "DF - Digital Foundations,DIS,DIWIT,Digital Inclusion,Digital inclusion policy,,Not this,Jo Bloggs,2\n"
    )

    result = validate_address_book_csv(text)

    assert result.address_book is None
    assert problems_of(result) == [
        "header: unknown column 'group'",
        "header: unknown column 'directorate'",
        "header: unknown column 'deputy_directorate'",
        "header: unknown column 'misdirected_topics'",
        "header: unknown column 'minister_name'",
        "header: unknown column 'entry_id'",
        "header: missing column 'team_slug'",
    ]


# ---- files ----


def test_the_example_address_book_is_valid():
    result = validate_address_book_file(EXAMPLES / "address_book.json")

    assert result.ok and len(result.address_book.entries) == 10


def test_a_csv_file_is_validated(tmp_path):
    path = tmp_path / "book.csv"
    path.write_text("team_slug,team,topics\ngrants,Grants Team,Funding\n")

    assert validate_address_book_file(path, organisation="Example").address_book.organisation == "Example"


def test_other_file_types_are_refused(tmp_path):
    path = tmp_path / "book.xlsx"
    path.write_text("x")

    with pytest.raises(ValueError, match="unsupported file type '.xlsx'"):
        validate_address_book_file(path)


def test_the_example_book_survives_a_trip_through_csv(tmp_path):
    book = AddressBook.model_validate_json((EXAMPLES / "address_book.json").read_text())
    path = tmp_path / "book.csv"
    with path.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["team_slug", "team", "topics", "keywords", "not_covered", "hierarchy"])
        for e in book.entries:
            writer.writerow(
                [e.team_slug, e.team, e.topics, "; ".join(e.keywords), e.not_covered or "", "; ".join(e.hierarchy)]
            )

    result = validate_address_book_file(path, organisation=book.organisation)

    assert result.address_book == book


def test_a_missing_file_is_a_problem_not_an_exception(tmp_path):
    result = validate_address_book_file(tmp_path / "nope.csv")

    assert problems_of(result) == [f"file: {tmp_path / 'nope.csv'} does not exist"]


def test_a_file_that_is_not_utf8_says_how_to_fix_it(tmp_path):
    path = tmp_path / "book.csv"
    path.write_bytes("team_slug,team,topics\ngrants,Café Team,Funding\n".encode("cp1252"))

    result = validate_address_book_file(path)

    assert not result.ok
    assert "is not UTF-8 text" in result.problems[0].message
    assert "CSV UTF-8" in result.problems[0].message


def test_a_directory_is_a_problem_not_an_exception(tmp_path):
    folder = tmp_path / "book.json"
    folder.mkdir()

    result = validate_address_book_file(folder)

    assert not result.ok
    assert result.problems[0].where == "file"


def test_problems_can_be_imported_from_the_package():
    assert isinstance(validate_address_book([{}]).problems[0], Problem)
