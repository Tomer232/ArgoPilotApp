"""Shared test setup: fixed settings from helpers.py and a test client."""

import os

from helpers import TEST_SETTINGS

# config.py stops the process without its settings. Always overwritten, never taken
# from the shell or a .env, so tests behave the same on every machine.
os.environ.update(TEST_SETTINGS)

import pytest  # noqa: E402  (must come after the settings are set)
from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from route_check import install  # noqa: E402


def pytest_configure(config):
    """Record which routes the tests call, and fail the run if one is never called (route_check.py)."""
    install(app, config)


@pytest.fixture
def client() -> TestClient:
    """A client that talks to the app in-process."""
    return TestClient(app)
