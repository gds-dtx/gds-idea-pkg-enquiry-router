"""Shared test configuration and fixtures."""

from pydantic_ai import models

# Tests use fake models. This makes any accidental call to a real model fail.
models.ALLOW_MODEL_REQUESTS = False


def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line("markers", "integration: tests that require external services")
