"""Models for the address book, the enquiry going in and the routing result coming out."""

from collections import Counter
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

NO_MATCH = "no_match"
"""Option the model returns when no team fits.

It contains an underscore, which a team slug can never contain, so it cannot clash with a team.
"""

SCHEMA_VERSION = 1

InputType = Literal["pq", "correspondence"]

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
TeamSlug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=80)]


class AddressBookEntry(BaseModel):
    """One team in the address book."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    team_slug: TeamSlug
    team: NonEmptyStr
    topics: NonEmptyStr
    keywords: list[NonEmptyStr] = Field(default_factory=list)
    not_covered: NonEmptyStr | None = None
    hierarchy: list[NonEmptyStr] = Field(default_factory=list)


class AddressBook(BaseModel):
    """A set of teams that enquiries can be routed to."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = SCHEMA_VERSION
    organisation: NonEmptyStr | None = None
    entries: list[AddressBookEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _slugs_are_unique(self) -> "AddressBook":
        counts = Counter(entry.team_slug for entry in self.entries)
        duplicates = sorted(slug for slug, count in counts.items() if count > 1)
        if duplicates:
            raise ValueError(f"duplicate team_slug: {', '.join(duplicates)}")
        return self


class Enquiry(BaseModel):
    """Something to route. The reference is never sent to the model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_type: InputType
    reference: NonEmptyStr
    text: NonEmptyStr


class RoutingResult(BaseModel):
    """Where an enquiry should go. `team_slug` is None when no team fits."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reference: NonEmptyStr
    team_slug: TeamSlug | None
    reasoning: NonEmptyStr
