# gds-idea-pkg-enquiry-router

Routes an enquiry (a parliamentary question or a letter) to the one team in an address book
that should answer it, and scores routing accuracy against a labelled set of examples.

Work in progress: the package can route, check an address book, evaluate and compare, from Python or
the command line. It is installed from this repository for now, not from a package index. See
[docs/plan.md](docs/plan.md).

## Prerequisites

- [uv](https://docs.astral.sh/uv/) for Python package management
- [git](https://git-scm.com/)
- [gitleaks](https://github.com/gitleaks/gitleaks) for pre-commit secret scanning (`brew install gitleaks`)

## Getting started

1. Clone the repository:

   ```bash
   git clone git@github.com:gds-dtx/gds-idea-pkg-enquiry-router.git
   cd gds-idea-pkg-enquiry-router
   ```

2. Install dependencies:

   ```bash
   uv sync
   ```

3. Set up pre-commit hooks:

   ```bash
   uv run pre-commit install
   ```

   This is done automatically when the project is first scaffolded.
   Pre-commit runs [ruff](https://docs.astral.sh/ruff/) on every commit
   to auto-fix lint issues and enforce formatting.

## Usage

Routing an enquiry gives a `RoutingResult`: the enquiry's `reference`, a `team_slug` (`None` when no team fits) and `reasoning`.

```python
import asyncio

from enquiry_router import AddressBook, AddressBookEntry, Enquiry, EnquiryRouter

book = AddressBook(
    organisation="Example Department",
    entries=[
        AddressBookEntry(team_slug="grants", team="Grants Team", topics="Grant funding for arts bodies"),
    ],
)
enquiry = Enquiry(input_type="pq", reference="12345", text="To ask the Secretary of State about grants.")


async def main() -> None:
    router = EnquiryRouter(book)
    result = await router.route(enquiry)
    print(result.team_slug, result.reasoning)


asyncio.run(main())
```

- The model can only answer with a slug from the address book, or `no_match`. Any other answer is retried, then `RouterError` is raised. Errors from AWS itself (throttling, missing credentials) are not wrapped and reach you as they are.
- Build one `EnquiryRouter` per address book and reuse it.
- The package never handles AWS credentials. It uses whatever AWS credentials are set up in your environment (for example `AWS_PROFILE`).

### Settings

`RouterConfig` holds the model, region and retries. Every project gets the same defaults, so routing matches everywhere:

| Setting | Default | Environment variable |
|---|---|---|
| `model_id` | `eu.anthropic.claude-sonnet-5-5` | `ENQUIRY_ROUTER_MODEL_ID` |
| `region` | `eu-west-2` | `ENQUIRY_ROUTER_REGION` |
| `retries` | `3` | `ENQUIRY_ROUTER_RETRIES` |

Each value comes from the first of these that is set: an argument, the environment variable, then the default.

```python
from enquiry_router import EnquiryRouter, RouterConfig

router = EnquiryRouter(book, RouterConfig(region="eu-west-1"))
```

Changing a default changes routing behaviour, so it is a new package version. AWS credentials are not part of the config; they come from your environment.

### Testing code that uses the router

Swap in a fake model with pydantic-ai's `override`, so no AWS call is made. Here `router` is the one built in the example above:

```python
from pydantic_ai.models.test import TestModel

with router.agent.override(model=TestModel()):
    ...
```

## Checking an address book

Check address book data before you use it, or before you load it anywhere. The check never raises on bad data: it returns every problem, each pointing at the entry it belongs to. That includes a file that is missing or not UTF-8 text. The only exception is a file that is neither `.json` nor `.csv`, which raises `ValueError`.

```python
from enquiry_router.validation import validate_address_book_file

result = validate_address_book_file("address_book.csv", organisation="Example Department")
print(result.summary())
book = result.address_book  # None unless there were no problems
```

```text
3 problems in the address book:
  row 14 (no team_slug): team_slug: Field required
  row 15 (cyber-legislation): topics: String should have at least 1 character
  address book: duplicate team_slug 'digital-inclusion' in row 2, row 3
```

It reads `.json` (an object with an `entries` list, as in [examples/address_book.json](examples/address_book.json), or just a list of entries) and `.csv`. If your data is already parsed, for example rows from a database, pass it to `validate_address_book(data)`. If you hold the text, use `validate_address_book_json(text)` or `validate_address_book_csv(text)`.

For CSV:

- The header row needs `team_slug`, `team` and `topics`, and may have `keywords`, `not_covered` and `hierarchy`. Any other column is reported by name.
- `keywords` and `hierarchy` cells are split on `;` or a new line, so a keyword can contain a comma.
- An empty cell means "not given".
- Row numbers are spreadsheet row numbers, so the header is row 1. Blank rows are skipped.
- A CSV has no place for the organisation, so pass `organisation=` if you want one recorded.

## Command line

Checking an address book, running an evaluation and comparing two runs are also available as the `enquiry-router` command (or `python -m enquiry_router`). Routing a single enquiry is Python only. `enquiry-router --help` lists the commands, and each takes `--help`.

```bash
enquiry-router validate address_book.csv
enquiry-router evaluate address_book.json eval_cases.jsonl
enquiry-router compare baseline.json candidate.json
```

| Command | What it does | Exit code |
|---|---|---|
| `validate ADDRESS_BOOK` | Checks a `.json` or `.csv` address book and lists every problem. `--organisation` is for CSV files. | 0 if valid, 1 if there are problems |
| `evaluate ADDRESS_BOOK EVAL_CASES` | Checks both files, then routes every case, prints the scores and saves a report. Nothing is sent to the model if either file has problems. | 0 when the run completes, however the scores look. 1 if the inputs are bad or AWS fails |
| `compare BASELINE CANDIDATE` | Compares two saved reports. If quality went down, the output starts with a clear warning. | 0 whenever the comparison runs |

Options for `evaluate`:

- `-o, --output PATH`: where to save the report. By default it is `eval-report-<date>-<time>.json` in the current folder. It will not overwrite an existing report unless you add `--force`, and it checks this, and that the folder exists and can be written to, before calling the model.
- `--concurrency N`: cases routed at once (default 5).
- `--run-by NAME`: who ran it, saved in the report (default: your login name).
- `--model-id`, `--region`, `--retries`: change the [settings](#settings) for that run only.

A usage mistake, such as a missing file or an out-of-range option, exits with 2.

## Try it

These examples need a clone of this repository. [examples/address_book.json](examples/address_book.json) is a fictional address book (a Department for Coasts and Waterways) with some deliberately close teams, such as harbour grants and lifeboat funding.

See exactly what the model is sent. This needs no AWS access:

```bash
uv run python examples/try_it.py --show-prompt
```

Route the sample questions, or your own. This calls Bedrock, so it needs AWS credentials in your shell:

```bash
uv run python examples/try_it.py
uv run python examples/try_it.py "To ask about funding for volunteer lifeboat crews."
```

Use `--model-id` and `--region` to try another model or region. They override the [settings](#settings) for that run.

## Evaluation

Measure routing accuracy against your own labelled examples. The package holds no eval data: each project keeps its own file, and the text in it must already have had personal data removed.

An eval file is JSONL, one case per line ([example](examples/eval_cases.jsonl)):

```json
{"case_id": "pq-001", "input_type": "pq", "text": "To ask the Secretary of State...", "expected_team_slug": "harbour-grants", "labelled_by": "jane.smith", "labelled_at": "2026-12-21", "notes": ""}
```

- `case_id` is unique in the file and is used as the enquiry's reference when the case is run.
- `input_type` is `pq` or `correspondence`, and scores are reported per type.
- `expected_team_slug` is one team, or `null` when no team should match. It must be written out.
- `labelled_by`, `labelled_at` and `notes` are optional.

```python
import asyncio
from pathlib import Path

from enquiry_router import AddressBook, EnquiryRouter
from enquiry_router.eval_cases import load_eval_cases
from enquiry_router.evaluation import evaluate

book = AddressBook.model_validate_json(Path("address_book.json").read_text())
cases = load_eval_cases("eval_cases.jsonl")

report = asyncio.run(evaluate(EnquiryRouter(book), cases, run_by="your.name"))
print(report.summary())
report.save("report.json")  # EvalReport.load("report.json") reads it back
```

`evaluate` routes every case, five at a time by default (`concurrency=`), and scores the answers. The report records how it was run: the model, region and retries, the package version, a fingerprint of the address book and of the eval cases, and when. Two scores are only comparable if those match. The fingerprints ignore notes and the order of cases, but change if a team, a label or a case's text changes.

A case whose label is not in the address book (for example a team that was renamed) is not scored. It is logged as a warning and listed at the top of `summary()`, and the accuracy leaves it out. A router error (the model never gave a valid answer) counts as wrong. An AWS error, such as missing credentials or throttling, stops the run instead, so it cannot look like bad routing.

### Comparing two runs

To test a change (a new address book, a new package version or another model), save a report before and after and compare them:

```python
from enquiry_router.comparison import compare
from enquiry_router.scoring import EvalReport

comparison = compare(EvalReport.load("baseline.json"), EvalReport.load("candidate.json"))
print(comparison.summary())
```

The comparison shows the change in accuracy overall and per input type, and lists the cases that were fixed, the cases that broke, and wrong cases that are now wrong in a different way. It also lists exactly what differs between the runs (model, region, retries, package version, address book and eval cases), so you can tell what caused a change.

Only cases that are in both reports, with the same label, are compared. Cases that are in only one report are listed by id at the end of the summary. If the two reports used different eval cases, or a label changed, or a report has no run details, the summary opens with a warning, because the scores are then not like for like.


## Development

### Running tests

```bash
uv run pytest
```

### Running linting manually

```bash
uv run ruff check src/ tests/
uv run ruff format --check src/ tests/
```

### Pre-commit hooks

Pre-commit hooks run automatically on `git commit`. They will:

- **Auto-fix** lint issues detected by `ruff check --fix`
- **Auto-format** code with `ruff format`
- **Check** YAML/TOML syntax, trailing whitespace, merge conflicts
- **Scan** for leaked secrets with gitleaks
- **Prevent** direct commits to `main`

If files are modified by the hooks, the commit will be aborted.
Review the changes, `git add` them, and commit again.

To run hooks against all files manually:

```bash
uv run pre-commit run --all-files
```

## Versioning

This project uses [hatch-vcs](https://github.com/ofek/hatch-vcs) for
automatic versioning from git tags. Versions are never set manually.

On merge to `main`, the auto-release workflow creates a new tag based on
PR labels:

- `bump:major` — major version bump
- `bump:minor` — minor version bump
- (default) — patch version bump

## Licence

[MIT License](LICENCE)
