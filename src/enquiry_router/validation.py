"""Check address book data and say exactly what is wrong, entry by entry. Nothing here raises on bad data."""

import csv
import io
import json
import re
from pathlib import Path

from pydantic import BaseModel, ValidationError

from enquiry_router.models import SCHEMA_VERSION, AddressBook, AddressBookEntry

CSV_REQUIRED_COLUMNS = ("team_slug", "team", "topics")
CSV_COLUMNS = (*CSV_REQUIRED_COLUMNS, "keywords", "not_covered", "hierarchy")
_CSV_LIST_COLUMNS = ("keywords", "hierarchy")
_BOOK_FIELDS = ("schema_version", "organisation")


class Problem(BaseModel):
    """One thing wrong with the address book, and where."""

    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.where}: {self.message}"


class ValidationResult(BaseModel):
    """Either a valid address book, or every problem found. `address_book` is set only when there are none."""

    address_book: AddressBook | None = None
    problems: list[Problem] = []

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> str:
        """One line when it is fine, otherwise every problem on its own line."""
        if self.address_book is not None:
            return f"OK: {len(self.address_book.entries)} teams."
        count = len(self.problems)
        lines = [f"{count} {'problem' if count == 1 else 'problems'} in the address book:"]
        return "\n".join([*lines, *(f"  {problem}" for problem in self.problems)])


def validate_address_book(data: object) -> ValidationResult:
    """Validate an address book given as parsed data.

    Args:
        data: Either an object shaped like `AddressBook` (with an `entries` list), or just a list of entries.

    Returns:
        The valid book, or every problem found, with the entry each one belongs to ("entry 3 (grants)").
    """
    if isinstance(data, list):
        book_fields: dict = {}
        entries: object = data
    elif isinstance(data, dict):
        book_fields = {name: value for name, value in data.items() if name != "entries"}
        entries = data.get("entries")
    else:
        return _failed("address book", "expected an object with an 'entries' list, or a list of entries")

    if not isinstance(entries, list):
        return _failed("address book", "'entries' must be a list of teams")
    return _check(book_fields, entries, [f"entry {number}" for number in range(1, len(entries) + 1)], [])


def validate_address_book_json(text: str) -> ValidationResult:
    """Validate an address book given as JSON text."""
    try:
        return validate_address_book(json.loads(text))
    except json.JSONDecodeError as error:
        return _failed("file", f"not valid JSON: {error}")


def validate_address_book_csv(text: str, *, organisation: str | None = None) -> ValidationResult:
    """Validate an address book given as CSV text, such as a spreadsheet export.

    The header row must have `team_slug`, `team` and `topics`, and may have `keywords`, `not_covered` and
    `hierarchy`. Any other column is a problem. `keywords` and `hierarchy` cells are split on `;` or a new line.
    Empty cells mean "not given". Row numbers are spreadsheet row numbers, so the header is row 1.

    Args:
        text: The CSV content.
        organisation: Recorded on the address book, since a CSV has no place for it.
    """
    rows = list(csv.reader(io.StringIO(text.removeprefix("\ufeff"))))
    if not rows or not any(cell.strip() for cell in rows[0]):
        return _failed("file", "the file has no header row")

    header = [cell.strip() for cell in rows[0]]
    problems = [
        Problem(where="header", message=f"unknown column '{name}'") for name in header if name not in CSV_COLUMNS
    ]
    problems += [
        Problem(where="header", message=f"column '{name}' appears more than once")
        for name in dict.fromkeys(header)
        if name in CSV_COLUMNS and header.count(name) > 1
    ]
    missing = [name for name in CSV_REQUIRED_COLUMNS if name not in header]
    problems += [Problem(where="header", message=f"missing column '{name}'") for name in missing]
    if missing:
        return ValidationResult(problems=problems)

    entries: list[dict] = []
    labels: list[str] = []
    for number, cells in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in cells):
            continue
        if len(cells) > len(header):
            problems.append(Problem(where=f"row {number}", message="has more cells than the header has columns"))
        entries.append(_csv_entry(header, cells))
        labels.append(f"row {number}")

    book_fields = {"organisation": organisation} if organisation else {}
    return _check(book_fields, entries, labels, problems)


def validate_address_book_file(path: Path | str, *, organisation: str | None = None) -> ValidationResult:
    """Validate a `.json` or `.csv` file. `organisation` is only used for CSV.

    A file that is missing, cannot be read or is not UTF-8 text (a spreadsheet export saved in another
    encoding, for example) is reported as a problem, like any other fault in the data.

    Raises:
        ValueError: If the file is neither `.json` nor `.csv`. That is a mistake in the call, not in the data.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in (".json", ".csv"):
        raise ValueError(f"unsupported file type '{path.suffix}': use .json or .csv")
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _failed("file", f"{path} does not exist")
    except UnicodeDecodeError:
        return _failed("file", f"{path} is not UTF-8 text. Save it as 'CSV UTF-8' (or UTF-8 JSON) and try again.")
    except OSError as error:
        return _failed("file", f"{path} could not be read: {error.strerror or error}")
    if suffix == ".json":
        return validate_address_book_json(text)
    return validate_address_book_csv(text, organisation=organisation)


def _csv_entry(header: list[str], cells: list[str]) -> dict:
    entry: dict = {}
    for name, cell in zip(header, cells, strict=False):
        if name not in CSV_COLUMNS or name in entry:
            continue
        if name in _CSV_LIST_COLUMNS:
            items = [item.strip() for item in re.split(r"[;\n]", cell) if item.strip()]
            if items:
                entry[name] = items
        elif cell.strip():
            entry[name] = cell.strip()
    return entry


def _check(book_fields: dict, entries: list, labels: list[str], problems: list[Problem]) -> ValidationResult:
    problems = list(problems)
    problems += [
        Problem(where="address book", message=f"unknown field '{name}'")
        for name in book_fields
        if name not in _BOOK_FIELDS
    ]
    if book_fields.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
        problems.append(
            Problem(where="address book", message=f"schema_version {book_fields['schema_version']!r} is not supported")
        )
    if not entries:
        problems.append(Problem(where="address book", message="there are no teams: it needs at least one"))

    where_by_slug: dict[str, list[str]] = {}
    for label, raw in zip(labels, entries, strict=True):
        slug = raw.get("team_slug") if isinstance(raw, dict) else None
        has_slug = isinstance(slug, str) and slug.strip() != ""
        where = f"{label} ({slug})" if has_slug else f"{label} (no team_slug)"
        if has_slug:
            where_by_slug.setdefault(slug, []).append(label)
        try:
            AddressBookEntry.model_validate(raw)
        except ValidationError as error:
            problems.append(Problem(where=where, message=_describe(error)))

    problems += [
        Problem(where="address book", message=f"duplicate team_slug '{slug}' in {', '.join(found)}")
        for slug, found in where_by_slug.items()
        if len(found) > 1
    ]

    if problems:
        return ValidationResult(problems=problems)
    try:
        return ValidationResult(address_book=AddressBook.model_validate({**book_fields, "entries": entries}))
    except ValidationError as error:
        return ValidationResult(problems=[Problem(where="address book", message=_describe(error))])


def _failed(where: str, message: str) -> ValidationResult:
    return ValidationResult(problems=[Problem(where=where, message=message)])


def _describe(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}" if problem["loc"] else problem["msg"]
        for problem in error.errors(include_url=False, include_input=False)
    )
