# gds-idea-pkg-enquiry-router

Routes an enquiry (a parliamentary question to start with) to the one team in an address book
that should answer it, and scores routing accuracy against a labelled set of examples.

Work in progress: the package has the models and the router. Evaluation and the command line are
still to come. See [docs/plan.md](docs/plan.md).

## Usage

```python
from enquiry_router import AddressBook, AddressBookEntry, Enquiry, EnquiryRouter

book = AddressBook(
    organisation="Example Department",
    entries=[
        AddressBookEntry(team_slug="grants", team="Grants Team", topics="Grant funding for arts bodies"),
    ],
)
enquiry = Enquiry(input_type="pq", reference="12345", text="To ask the Secretary of State about grants.")

router = EnquiryRouter(book, model="bedrock:eu.anthropic.claude-sonnet-5-5")  # or any pydantic-ai model
result = await router.route(enquiry)
```

A `RoutingResult` has the enquiry's `reference`, a `team_slug` (`None` when no team fits) and `reasoning`.

- The model can only answer with a slug from the address book, or `no_match`. Any other answer is retried, then `RouterError` is raised.
- Build one `EnquiryRouter` per address book and reuse it.
- The package never handles AWS credentials. Pass a model that is already set up.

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
