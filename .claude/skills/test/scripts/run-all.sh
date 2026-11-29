#!/usr/bin/env bash
# Run every test suite in the repo and print one line per suite.
#   bash .claude/skills/test/scripts/run-all.sh
# Suites: registry, weather and planner (pytest), frontend (vitest, lint, build),
# then a dependency audit for each of the four services (uv audit, npm audit), failing only on critical.
# The Playwright test (npm run test:ui) is not run here; CI runs it in the frontend-ui job.
# Each suite's full output goes to $LOG_DIR/<suite>.log (default /tmp/agropilot-tests).
# Exit code 0 only when every suite passed. Used by the deploy and submit-task skills.

set -u

REPO="$(cd "$(dirname "$0")/../../../.." && pwd)"
LOG_DIR="${LOG_DIR:-/tmp/agropilot-tests}"
FAILED=0

# Run one suite in a folder, save its output, print "PASS|FAIL <suite>  (log)".
run_suite() {
  local name="$1" folder="$2"; shift 2
  local log="$LOG_DIR/$name.log"
  if (cd "$REPO/$folder" && "$@") > "$log" 2>&1; then
    echo "PASS  $name  ($log)"
  else
    echo "FAIL  $name  ($log)"
    FAILED=1
  fi
}

# True if the frontend dev server answers on port 3000.
frontend_running() {
  [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:3000/)" != "000" ]
}

mkdir -p "$LOG_DIR"

run_suite registry services/registry-service uv run pytest -n auto -q --cov
run_suite weather  services/weather-service  uv run pytest -n auto -q --cov
run_suite planner  services/planner-service  uv run pytest -n auto -q --cov
run_suite frontend-test services/frontend npm run coverage
run_suite frontend-lint services/frontend npm run lint

# npm run build rewrites .next, which breaks a running dev server.
if frontend_running; then
  echo "SKIP  frontend-build  (the frontend runs on :3000; stop it to build)"
  FAILED=1
else
  run_suite frontend-build services/frontend npm run build
fi

# Dependency audits, as in CI: fail only on a critical advisory (ci/audit/README.md).
# uv audit exits 1 on any finding, so its JSON report goes through our gate.
UV_AUDIT='uv audit --locked --output-format json --preview-features audit-command,json-output > .audit.json 2> /dev/null; python3 ../../ci/audit/uv_audit_gate.py .audit.json; status=$?; rm -f .audit.json; exit $status'
run_suite registry-audit services/registry-service sh -c "$UV_AUDIT"
run_suite weather-audit  services/weather-service  sh -c "$UV_AUDIT"
run_suite planner-audit  services/planner-service  sh -c "$UV_AUDIT"
run_suite frontend-audit services/frontend npm audit --audit-level=critical

exit "$FAILED"
