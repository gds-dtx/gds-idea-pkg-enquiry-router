"""The router: one agent per address book, returning one team or no match."""

from typing import Literal

from pydantic import BaseModel, Field, create_model
from pydantic_ai import Agent, RunContext
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models.bedrock import BedrockConverseModel
from pydantic_ai.providers.bedrock import BedrockProvider

from enquiry_router.config import RouterConfig
from enquiry_router.deps import RouterDeps
from enquiry_router.models import NO_MATCH, AddressBook, Enquiry, RoutingResult
from enquiry_router.prompts import render_enquiry, render_instructions


class RouterError(Exception):
    """The model answered, but never with a valid answer, even after retries.

    AWS and boto errors (throttling, missing credentials) are not wrapped. They propagate as they are.
    """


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
        config: Model, region and retries. Defaults to `RouterConfig()`, which also reads
            `ENQUIRY_ROUTER_` environment variables.

    In tests, swap the model with `router.agent.override(model=...)`.
    """

    def __init__(self, address_book: AddressBook, config: RouterConfig | None = None) -> None:
        self._address_book = address_book
        self._config = config or RouterConfig()
        config = self._config
        self._deps = RouterDeps(address_book=address_book)
        self._agent: Agent[RouterDeps, BaseModel] = Agent(
            BedrockConverseModel(config.model_id, provider=BedrockProvider(region_name=config.region)),
            deps_type=RouterDeps,
            output_type=build_output_model(address_book),
            retries=config.retries,
        )

        @self._agent.instructions
        def _instructions(ctx: RunContext[RouterDeps]) -> str:
            return render_instructions(ctx.deps)

    @property
    def address_book(self) -> AddressBook:
        """The address book this router routes to."""
        return self._address_book

    @property
    def config(self) -> RouterConfig:
        """The settings this router was built with."""
        return self._config

    @property
    def agent(self) -> Agent[RouterDeps, BaseModel]:
        """The underlying pydantic-ai agent, for `override` in tests."""
        return self._agent

    async def route(self, enquiry: Enquiry) -> RoutingResult:
        """Route one enquiry.

        Returns:
            The chosen team, or `team_slug=None` when no team fits, with the model's reasoning.

        Raises:
            RouterError: If the model never gives a valid answer. Errors from AWS itself are not caught.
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
