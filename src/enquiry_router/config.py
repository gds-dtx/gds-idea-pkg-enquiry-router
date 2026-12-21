"""Settings for the router. Every project gets the same defaults unless it chooses otherwise."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RouterConfig(BaseSettings):
    """How the router calls its model.

    Each value comes from the first of these that is set: an argument, an `ENQUIRY_ROUTER_` environment
    variable (for example `ENQUIRY_ROUTER_REGION`), then the default. AWS credentials are never part of
    this config: they come from the environment, as for any AWS client.

    Changing a default changes routing behaviour, so it is a new package version.
    """

    model_config = SettingsConfigDict(env_prefix="ENQUIRY_ROUTER_", frozen=True, extra="forbid")

    model_id: str = Field(default="eu.anthropic.claude-sonnet-5-5", min_length=1, description="Bedrock model ID.")
    region: str = Field(default="eu-west-2", min_length=1, description="AWS region Bedrock is called in.")
    retries: int = Field(default=3, ge=0, le=10, description="Times the model is asked again after an invalid answer.")
