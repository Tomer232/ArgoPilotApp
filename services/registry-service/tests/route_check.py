"""Endpoint coverage: the test run fails if any route of the app was never called by a test.

conftest.py calls install(app, config) once. From then on:
1. RouteRecorder (an ASGI middleware around the app) notes, for every request a test
   sends through a TestClient, the route it reaches and the test that sent it.
2. Under pytest-xdist each worker sends its notes to the controller when it finishes,
   which merges them (pytest_testnodedown). Without xdist the one process has them all.
3. At the end of the run every (method, path) of the app must have been called at least
   once; a table is printed (and added to the GitHub job summary when there is one), and
   each route no test called is named and fails the run.

The check runs only on the whole suite (no file or test named on the command line), so
running one test file still works; -k and --deselect are still checked.
The same file is copied into each Python service's tests/ folder.
"""

import os
from collections import defaultdict

import pytest
from starlette.routing import Match

# (method, route path) -> ids of the tests that called it, in this process.
CALLS: dict[tuple[str, str], set[str]] = defaultdict(set)


def flat_routes(routes) -> list:
    """Every route of the app, with the routers added by include_router() opened up."""
    flat = []
    for route in routes:
        inner = getattr(route, "original_router", None)  # FastAPI 0.16x wraps each include_router()
        flat.extend(flat_routes(inner.routes) if inner is not None else [route])
    return flat


def app_endpoints(routes) -> set[tuple[str, str]]:
    """Every (method, path) the app answers.

    HEAD is left out where Starlette added it on its own next to GET (the /docs pages);
    a route declared with HEAD only would still be listed.
    """
    endpoints = set()
    for route in routes:
        methods = getattr(route, "methods", None) or set()
        for method in methods:
            if not (method == "HEAD" and "GET" in methods):
                endpoints.add((method, route.path))
    return endpoints


def current_test() -> str:
    """The id of the running test, from the variable pytest sets ("path::name (call)")."""
    return os.environ.get("PYTEST_CURRENT_TEST", "outside a test").rsplit(" ", 1)[0]


class RouteRecorder:
    """ASGI middleware: before each request, note which route it will reach and which test sent it."""

    def __init__(self, app, routes):
        """Wrap `app`; `routes` is the flat route list to match requests against."""
        self.app = app
        self.routes = routes

    async def __call__(self, scope, receive, send):
        """Record the request (only a full match: right path and method), then pass it on unchanged."""
        if scope["type"] == "http":
            for route in self.routes:
                match, _ = route.matches(scope)
                if match == Match.FULL:
                    CALLS[(scope["method"], route.path)].add(current_test())
                    break
        await self.app(scope, receive, send)


def markdown_table(rows) -> str:
    """The table as GitHub markdown, for the job summary."""
    lines = ["| Method | Path | Tests |", "|---|---|---|"]
    lines += [f"| {method} | `{path}` | {count} |" for method, path, count in rows]
    return "\n".join(lines) + "\n"


class RouteCheck:
    """The pytest plugin: merges the notes from xdist workers and checks them at the end."""

    def __init__(self, endpoints):
        """`endpoints`: every (method, path) of the app."""
        self.endpoints = endpoints
        self.rows = None  # (method, path, number of tests), set when the check ran
        self.missing = []

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        """xdist controller: add the notes of one finished worker."""
        for method, path, tests in node.workeroutput.get("route_calls", []):
            CALLS[(method, path)].update(tests)

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session):
        """Worker: send the notes to the controller. Otherwise: compare with the app and fail if a route is missing."""
        config = session.config
        if hasattr(config, "workeroutput"):  # an xdist worker
            config.workeroutput["route_calls"] = [(m, p, sorted(t)) for (m, p), t in CALLS.items()]
            return
        if config.option.collectonly or config.args_source != pytest.Config.ArgsSource.TESTPATHS:
            return
        self.rows = [(m, p, len(CALLS.get((m, p), ()))) for m, p in sorted(self.endpoints, key=lambda e: (e[1], e[0]))]
        self.missing = [(m, p) for m, p, count in self.rows if count == 0]
        summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_file:
            with open(summary_file, "a") as summary:
                summary.write("### API routes called by tests\n\n" + markdown_table(self.rows) + "\n")
        if self.missing and session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter):
        """Print the table, and name every route no test called."""
        if self.rows is None:
            return
        terminalreporter.section("API routes called by tests")
        for method, path, count in self.rows:
            terminalreporter.write_line(f"{method:<7} {path:<40} {count:>4}")
        if self.missing:
            for method, path in self.missing:
                terminalreporter.write_line(f"FAILED: no test calls {method} {path}", red=True, bold=True)
        else:
            terminalreporter.write_line(f"All {len(self.rows)} routes are called by at least one test.", green=True)


def install(app, config) -> None:
    """Wrap the app in the recorder and register the check. Call once, from pytest_configure."""
    routes = flat_routes(app.routes)
    app.add_middleware(RouteRecorder, routes=routes)
    config.pluginmanager.register(RouteCheck(app_endpoints(routes)), "route_check")
