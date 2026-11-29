# Dependency audit gates

`uv audit` fails on any advisory and `npm audit` reports every level, but the task wants the job to fail only on **critical**. These two scripts read the JSON reports and exit 1 only if a finding is critical: GHSA severity `critical`, or a CVSS score of 9.0 or more. Every finding is printed (id, package, version or vulnerable range, severity), then one PASS/FAIL line.

- `uv_audit_gate.py` reads `uv audit --locked --output-format json`. uv's JSON (schema `preview`) has no severity field, so each finding is looked up by its GHSA id (its `id`, or a GHSA alias) on `https://api.github.com/advisories/<id>`; other ids go to OSV (`https://api.osv.dev/v1/vulns/<id>`), which gives a label or a GHSA alias. Adverse statuses (for example a yanked package) are printed, never fail the job.
- `npm_audit_gate.mjs` reads `npm audit --json` (report version 2). Findings are the advisory objects in each package's `via` list; npm gives each one a severity, so a lookup is only needed when severity and score are both missing.
- A lookup that fails (network, rate limit, no severity anywhere) counts as critical: the gate fails closed. With `GITHUB_TOKEN` set, GitHub lookups use it (higher rate limit).

## Run

```bash
# Python service (from services/registry-service; uv exits 1 when it finds anything, so ignore its code)
uv audit --locked --output-format json --preview-features audit-command,json-output > /tmp/uv-audit.json || true
python3 ../../ci/audit/uv_audit_gate.py /tmp/uv-audit.json

# Frontend (from services/frontend)
npm audit --json > /tmp/npm-audit.json || true
node ../../ci/audit/npm_audit_gate.mjs /tmp/npm-audit.json

# The fixtures (from the repo root): critical exits 1, high exits 0
python3 ci/audit/uv_audit_gate.py ci/audit/fixtures/uv-critical.json
node ci/audit/npm_audit_gate.mjs ci/audit/fixtures/npm-high.json

# The gates' own tests (no network)
uv run --no-project --with pytest pytest ci/audit
node --test ci/audit/npm_audit_gate.test.mjs
```

The fixtures are real reports captured from throwaway projects outside this repo (PyYAML 5.3.1, cryptography 41.0.7, Jinja2 3.1.2; minimist 1.2.5, semver 7.5.1), trimmed to the findings each one needs. They are reports, not packages: nothing vulnerable is in any `uv.lock` or `package-lock.json`. The uv fixtures have no severity in them (uv never writes one), so running them checks the real GitHub lookup too.

## What a green audit means

A green audit means that today, no locked version matches an advisory rated critical in the public databases. It does not mean the packages are safe: high and lower findings still pass (they are printed in the log to read), advisories are only as complete as the databases behind them, a new critical advisory can turn tomorrow's run red with no change in our code, and the audit says nothing about bugs in our own code or about a package that is malicious but not yet reported.
