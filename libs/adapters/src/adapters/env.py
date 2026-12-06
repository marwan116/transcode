"""Configuration from environment variables, read once when a service starts."""

import os


def required_env(name: str) -> str:
    """Return the variable's value, or raise RuntimeError so the service fails at startup."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} must be set")
    return value
