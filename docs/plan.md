# Plan: enquiry router package (`gds-dtx/gds-idea-pkg-enquiry-router`)

A Python package that routes an incoming enquiry (PQs first, later FOI requests and
correspondence) to the one responsible team in an address book, and lets a project
evaluate routing accuracy against its own labelled data.

A new, better replacement for the ai-pqs router (`src/pqs/stages/route.py`), not a port.
No compatibility with the current ai-pqs address book or code is required. ai-pqs moving to
the package is a separate, later decision.

## Goals

- Identical routing logic in every project, pinned by package version.
- One standard address book format, validated by the package.
- Any project can run an evaluation with its own address book and eval set and get a score.
- Compare two runs (new address book, or new package version) before adopting a change.

## Not in scope (for now)

- Integrating with ai-pqs.
- Storing address books, versions or eval data. Each project owns that.
- Responders (minister etc.). Callers look these up from their own data by `team_slug`.
- Publishing to the package index. Install from the git repo with a pinned tag.
- Running evaluations in CI (no Bedrock access in CI).
- PII removal (separate work, different project).

## Decisions

| Topic | Decision |
|---|---|
| Repo | `gds-dtx/gds-idea-pkg-enquiry-router`, public, import name `enquiry_router` |
| Scaffolding | `idea-app init python enquiry-router --org gds-dtx --no-publish` (needs app-kit change below) |
| Install | `enquiry-router @ git+https://github.com/gds-dtx/gds-idea-pkg-enquiry-router@vX.Y.Z` |
| Key | `team_slug`: readable, unique, lowercase-hyphen slug, set once and never changed |
| Routing output | Exactly one team: `team_slug` and `reasoning` |
| Model access | Caller passes a pydantic-ai model (or model ID and region); package never manages credentials |
| Eval data | Brought by each project, never committed to the package repo |
| Test fixtures | Synthetic only (public repo) |
| Versioning | Any prompt or rendering change is at least a minor bump with a changelog entry |

## Models (pydantic)

- `AddressBookEntry`: `team_slug`, `team` (display name), `topics` (required);
  `keywords`, `not_covered`, `hierarchy: list[str]` (optional).
- `AddressBook`: `schema_version`, `organisation`, `entries`. Validators: unique `team_slug`,
  slug format, at least one entry, non-empty `team` and `topics`, supported `schema_version`.
- `Enquiry`: `input_type` (`pq` or `correspondence`; a label only, not used in the prompt), `reference` (required, e.g. UIN; for logging), `text`.
  The reference is never sent to the model.
- `RoutingResult`: `reference` (copied from the enquiry by the package), `team_slug`
  (`str | None`; `None` means no team in the book fits), `reasoning`.
- Output constraint: the router builds its pydantic-ai output model from the address book, so
  the model can only return one of the book's slugs or the reserved `no_match` option
  (`Literal[*slugs, "no_match"]`, with a description telling it when to use `no_match`).
  The package maps `no_match` to `team_slug=None` before returning, so callers never see the
  string. `no_match` is a reserved slug that address book validation rejects.
  Anything else fails validation and is retried, then raises `RouterError`.
- `EvalCase`: `case_id`, `input_type`, `text`, `reference`, `expected_team_slug`,
  `labelled_by`, `labelled_at`, `notes`.
- `EvalReport`: accuracy overall and per input type, number of cases, per-case predictions,
  errors, warnings (labels pointing at unknown slugs), run details (package version, model ID,
  address book hash, eval set hash, run by, run at).

## Eval set format

JSONL, one case per line, kept in the calling project:

```json
{"case_id": "pq-1972890", "input_type": "pq", "text": "To ask the Secretary of State...", "reference": "53393", "expected_team_slug": "dormant-assets", "labelled_by": "jane.smith", "labelled_at": "2026-12-21", "notes": ""}
```

Scoring is exact match on `expected_team_slug`, where `null` means "no team fits". Close calls:
label the best team, explain in `notes`.

## Package features

1. Validation: `validate_address_book(data)` returns the book or a list of rejected entries
   with reasons (for loader dry-runs).
2. Routing: `EnquiryRouter(address_book, model).route(enquiry) -> RoutingResult`.
3. Evaluation: `evaluate(router, cases) -> EvalReport`.
4. Comparison: `compare(baseline, candidate)` lists changed predictions and score deltas.
5. CLI: `enquiry-router validate`, `evaluate`, `compare` (JSON address book, JSONL eval set,
   JSON report).
6. Helper to suggest `team_slug`s from team names (a person checks them once).

## App-kit change (before scaffolding)

Small PR to `co-cddo/gds-idea-app-kit` (pull `main` first; #69 added the `{{org}}` variable):

1. `--org [co-cddo|gds-dtx]` on `init` and `adopt`, default `co-cddo`.
2. Use it for CODEOWNERS teams, the README clone URL and the printed `gh repo create` command.
3. Store `org` in the `[tool.gds-idea-app-kit]` manifest so `update` keeps using it.
4. Leave workflow `uses: co-cddo/gds-idea-workflows-catalogue/...` (public, works from gds-dtx)
   and the index URL unchanged.

Checked: gds-dtx has the standard teams and the AI reviewer app secrets. To check: the
`ai-reviewer-role` OIDC trust policy allows `repo:gds-dtx/*`.

## Build phases

1. App-kit `--org` change.
2. Repo setup: scaffold; `gh repo create gds-dtx/gds-idea-pkg-enquiry-router --public --source . --push`;
   `idea-gh init --type python-package --org gds-dtx`.
3. Models and validation, with synthetic fixtures.
4. Prompt rendering and router.
5. Evaluation, comparison and CLI.

## Notes for whoever adopts it

- DCMS data today has row-number IDs, a duplicated "Digital Inclusion" row, a row with no team
  (Cyber Legislation) and an empty row (Platform Engineering & Cyber). These need cleaning
  when converted.
- First labels could come from reviewing existing prod router predictions, plus some labelled
  blind to avoid anchoring.
