"""The router: one agent per address book, returning one team or no match."""

import os
from typing import Literal

from pydantic import BaseModel, Field, create_model
from pydantic_ai import Agent, RunContext
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models import Model

from enquiry_router.deps import RouterDeps
from enquiry_router.models import NO_MATCH, AddressBook, Enquiry, RoutingResult
from enquiry_router.prompts import render_enquiry, render_instructions

DEFAULT_MODEL = "bedrock:eu.anthropic.claude-sonnet-5-5"
"""The model every project routes with unless it chooses another, so routing stays the same everywhere."""

MODEL_ENV_VAR = "ENQUIRY_ROUTER_MODEL"
"""Environment variable that overrides `DEFAULT_MODEL`. A model argument to `EnquiryRouter` overrides both."""


class RouterError(Exception):
    """The model could not give a valid answer, even after retries."""


def resolve_model(model: Model | str | None = None) -> Model | str:
    """Pick the model: the argument if given, else `ENQUIRY_ROUTER_MODEL`, else `DEFAULT_MODEL`."""
    if model is not None:
        return model
    return os.environ.get(MODEL_ENV_VAR) or DEFAULT_MODEL


def build_output_model(address_book: AddressBook) -> type[BaseModel]:
    """The answer the model must give, limited to this book's slugs plus `no_match`.

    `reasoning` comes first so the model explains itself before it picks a team.
    """
    slugs = (*(entry.team_slug for entry in address_book.entries), NO_MATCH)
    return create_model(
        "RouterOutput",
        reasoning=(str, Field(description="Two or three sentences explaining the choice.")),
        team_slug=(
            # The slugs are only known at runtime, so type checkers cannot see this is a valid Literal.
            Literal[slugs],  # type: ignore[valid-type]
            Field(description=f"The slug of the one team that should answer, or {NO_MATCH} if none fits."),
        ),
    )


class EnquiryRouter:
    """Routes enquiries to one team in a single address book.

    Build one router per address book and reuse it.

    Args:
        address_book: The teams an enquiry can be routed to.
        model: A pydantic-ai model or model string. Defaults to `ENQUIRY_ROUTER_MODEL`, then `DEFAULT_MODEL`.
        retries: How many times the model is asked again after an invalid answer before `RouterError`.
    """

    def __init__(self, address_book: AddressBook, model: Model | str | None = None, *, retries: int = 3) -> None:
        self._deps = RouterDeps(address_book=address_book)
        self._agent = Agent(
            resolve_model(model),
            deps_type=RouterDeps,
            output_type=build_output_model(address_book),
            retries=retries,
        )

        @self._agent.instructions
        def _instructions(ctx: RunContext[RouterDeps]) -> str:
            return render_instructions(ctx.deps)

    async def route(self, enquiry: Enquiry) -> RoutingResult:
        """Route one enquiry.

        Returns:
            The chosen team, or `team_slug=None` when no team fits, with the model's reasoning.

        Raises:
            RouterError: If the model never gives a valid answer.
        """
        try:
            run = await self._agent.run(render_enquiry(enquiry), deps=self._deps)
        except UnexpectedModelBehavior as error:
            raise RouterError(f"No valid answer for enquiry {enquiry.reference}: {error}") from error

        output = run.output
        return RoutingResult(
            reference=enquiry.reference,
            team_slug=None if output.team_slug == NO_MATCH else output.team_slug,
            reasoning=output.reasoning,
        )
