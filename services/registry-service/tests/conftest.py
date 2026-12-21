"""Shared test setup: every test gets its own fresh copy of the seeded database."""

import os
import shutil
import subprocess
from pathlib import Path

# config.py stops the process without DATABASE_URL. Tests need no .env: this file
# is never opened (mode=rw never creates it); each test points the app at its copy.
# Always overwritten, never taken from the shell, so a production URL there is never used.
os.environ["DATABASE_URL"] = "sqlite:///unused-by-tests.db"
# The photo settings (optional) for test_photo.py: a fake bucket in moto, so a real one
# in the shell is never used.
os.environ["AWS_S3_BUCKET"] = "test-photos"
os.environ["AWS_REGION"] = "us-east-1"

import pytest  # noqa: E402  (must come after the settings are set)
from fastapi.testclient import TestClient
from moto import mock_aws
from sqlalchemy import make_url

from db import make_engine
from helpers import ON_POSTGRES, use_database
from main import app
from route_check import install
from seed import seed_database
from tables import metadata

SERVICE_DIR = Path(__file__).parent.parent


def pytest_configure(config):
    """Before any test: refuse a TEST_DATABASE_URL whose database name doesn't end in _test, or with -n.

    Every test wipes that database, so it must never be the real "registry", and two
    workers would wipe each other's data. Then start the route check (route_check.py).
    """
    if ON_POSTGRES and not (make_url(os.environ["TEST_DATABASE_URL"]).database or "").endswith("_test"):
        raise pytest.UsageError("TEST_DATABASE_URL must name a database ending in _test (it is wiped).")
    if ON_POSTGRES and config.getoption("numprocesses", None):
        raise pytest.UsageError(
            "TEST_DATABASE_URL runs every test on one shared database, so it must run serially: drop -n."
        )
    install(app, config)


@pytest.fixture(scope="session", autouse=True)
def no_real_aws():
    """For the whole run: fake AWS credentials only, so no test can reach the real bucket.

    The credential and config files point at /dev/null and AWS_PROFILE is removed, so
    even a laptop with ~/.aws/credentials gives boto3 nothing real to sign with.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("AWS_ACCESS_KEY_ID", "testing")
        patch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        patch.delenv("AWS_SESSION_TOKEN", raising=False)
        patch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/dev/null")
        patch.setenv("AWS_CONFIG_FILE", "/dev/null")
        patch.delenv("AWS_PROFILE", raising=False)
        yield


@pytest.fixture(autouse=True)
def fake_aws(no_real_aws):
    """Every test runs inside moto: AWS calls go to an in-memory fake, fresh for each test."""
    with mock_aws():
        yield


@pytest.fixture(scope="session")
def seeded_db(tmp_path_factory) -> Path:
    """Run the real seed_registry.sh once per test run, into a temp folder."""
    path = tmp_path_factory.mktemp("seed") / "registry.db"
    subprocess.run(
        ["bash", "seed_registry.sh", str(path)],
        cwd=SERVICE_DIR,
        check=True,
        capture_output=True,
    )
    return path


@pytest.fixture
def db_path(request, tmp_path, monkeypatch) -> Path | None:
    """A fresh seeded database for this test, and point the app at it.

    SQLite (default): a private copy of the seeded file; returns its path.
    PostgreSQL (TEST_DATABASE_URL set): drop every table and seed again; returns None.
    """
    if ON_POSTGRES:
        engine = use_database(monkeypatch, os.environ["TEST_DATABASE_URL"])
        metadata.drop_all(engine)
        seed_database(engine)
        yield None
    else:
        path = tmp_path / "registry.db"
        shutil.copy(request.getfixturevalue("seeded_db"), path)
        engine = use_database(monkeypatch, f"sqlite:///{path}")
        yield path
    engine.dispose()  # no connection survives into the next test


@pytest.fixture
def conn(tmp_path):
    """A connection to an empty database (tables, no rows), for testing repository.py without HTTP.

    A new SQLite file, or the TEST_DATABASE_URL database with its tables made again.
    Everything a test writes is rolled back at the end.
    """
    url = os.environ["TEST_DATABASE_URL"] if ON_POSTGRES else f"sqlite:///{tmp_path / 'empty.db'}"
    creator = make_engine(url, creating=True)
    metadata.drop_all(creator)
    metadata.create_all(creator)
    creator.dispose()
    engine = make_engine(url)  # the same kind of engine the running service uses
    with engine.connect() as connection:
        yield connection
    engine.dispose()


@pytest.fixture
def client(db_path) -> TestClient:
    """Sends requests straight to the app, no server needed."""
    return TestClient(app)
