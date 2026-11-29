"""Errors shared by every route: unknown URL, wrong method, database down, query parameters."""

import pytest
from fastapi.testclient import TestClient

from helpers import assert_problem, sqlite_only, use_database
from main import app


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_unknown_url_is_404(client):
    assert_problem(client.get("/v1/nothing-here"), 404, "NOT_FOUND")


def test_docs_are_on(client):
    """The frontend's prompt reads the API at /docs (Y13)."""
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert docs.headers["content-type"].startswith("text/html")
    assert "swagger" in docs.text.lower()
    assert client.get("/openapi.json").json()["info"]["title"] == "AgroPilot registry-service"


def test_redoc_and_swagger_redirect_pages_are_served(client):
    """FastAPI's other two docs pages, on because /docs is (Y13): ReDoc and Swagger's OAuth2 redirect."""
    redoc = client.get("/redoc")
    assert redoc.status_code == 200
    assert redoc.headers["content-type"].startswith("text/html")
    assert '<redoc spec-url="/openapi.json">' in redoc.text
    redirect = client.get("/docs/oauth2-redirect")
    assert redirect.status_code == 200
    assert redirect.headers["content-type"].startswith("text/html")
    assert "oauth2" in redirect.text.lower()


def test_wrong_method_is_405_without_code(client):
    response = client.post("/v1/crops")
    body = assert_problem(response, 405, None)
    assert body["title"] == "Method Not Allowed"
    assert response.headers["allow"] == "GET"


@pytest.mark.parametrize(
    "method, url, allow",
    [
        ("PUT", "/v1/farms", "GET, POST"),
        ("PUT", "/v1/farms/b7e2c0a0-3c1d-4f0a-9a11-0c5d2e6f1001", "DELETE, GET, PATCH"),
        ("PUT", "/v1/plots", "GET, POST"),
        ("PUT", "/v1/plots/c8f3d1b0-4d2e-5a1b-8b22-1d6e3f702002", "DELETE, GET, PATCH"),
        ("DELETE", "/v1/emitters/dripnet-pc-1.0", "GET"),
    ],
)
def test_405_allow_header_lists_every_method(client, method, url, allow):
    response = client.request(method, url)
    assert response.status_code == 405
    assert response.headers["allow"] == allow


def test_422_title_matches_spec(client):
    body = assert_problem(client.post("/v1/farms", json={"name": ""}), 422, "VALIDATION")
    assert body["title"] == "Unprocessable Entity"


def test_unknown_query_parameter_is_422(client):
    assert_problem(client.get("/v1/farms?x=1"), 422, "VALIDATION")
    assert_problem(client.get("/v1/plots?farmid=abc"), 422, "VALIDATION")


def test_repeated_query_parameter_is_422(client):
    """A filter given twice is ambiguous, like an unknown one (QA-6, live QA)."""
    farm = "b7e2c0a0-3c1d-4f0a-9a11-0c5d2e6f1001"
    body = assert_problem(client.get(f"/v1/plots?farm_id={farm}&farm_id={farm}"), 422, "VALIDATION")
    assert body["detail"] == "Query parameter given more than once: farm_id"
    assert client.get(f"/v1/plots?farm_id={farm}").status_code == 200


# --- Database unreachable -------------------------------------------------


@sqlite_only
def test_missing_database_is_503_with_retry_after(tmp_path, monkeypatch):
    missing = tmp_path / "missing.db"
    use_database(monkeypatch, f"sqlite:///{missing}")
    response = TestClient(app).get("/v1/farms")
    assert_problem(response, 503, "UNAVAILABLE")
    assert response.headers["retry-after"] == "5"
    assert not missing.exists()  # mode=rw: no empty database was created


@sqlite_only
def test_corrupt_database_is_503(tmp_path, monkeypatch):
    garbage = tmp_path / "garbage.db"
    garbage.write_text("this is not a database")
    use_database(monkeypatch, f"sqlite:///{garbage}")
    assert_problem(TestClient(app).get("/v1/plots"), 503, "UNAVAILABLE")


@sqlite_only
def test_database_removed_while_running_is_503(client, db_path):
    assert client.get("/v1/farms").status_code == 200
    db_path.unlink()
    assert_problem(client.get("/v1/farms"), 503, "UNAVAILABLE")


@sqlite_only
def test_health_is_503_with_retry_after_when_the_database_is_missing(tmp_path, monkeypatch):
    """O126: /health runs a query, so a missing database is 503 UNAVAILABLE with Retry-After: 5,
    and the frontend's status line shows the registry as down."""
    use_database(monkeypatch, f"sqlite:///{tmp_path / 'missing.db'}")
    response = TestClient(app).get("/health")
    assert_problem(response, 503, "UNAVAILABLE")
    assert response.headers["retry-after"] == "5"


def test_other_http_errors_keep_their_status_and_headers():
    """errors.handle_http_error: a status with no special rule (here 401) is passed on as problem+json."""
    from fastapi import HTTPException

    from errors import handle_http_error

    exc = HTTPException(status_code=401, detail="Not allowed", headers={"WWW-Authenticate": "Basic"})
    response = handle_http_error(None, exc)  # the request is not used for this status
    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["www-authenticate"] == "Basic"
    assert b"Not allowed" in response.body


def test_unexpected_error_is_a_503_problem():
    """errors.handle_unexpected_error: any crash becomes a 503 problem+json with Retry-After."""
    from errors import handle_unexpected_error

    response = handle_unexpected_error(None, RuntimeError("boom"))
    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["retry-after"] == "5"
    assert b"Unexpected server error" in response.body
