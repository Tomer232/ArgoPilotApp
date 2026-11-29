"""Fail the job only when a `uv audit --output-format json` report has a critical finding.

Usage: python3 ci/audit/uv_audit_gate.py <report.json>

uv's JSON report carries no severity, so every finding is looked up by its id:
GitHub's advisory API for GHSA ids, OSV for the others. A lookup that fails
counts as critical, so the gate fails closed.
"""

import json
import os
import sys
import urllib.request

GITHUB_ADVISORY_URL = "https://api.github.com/advisories/"
OSV_URL = "https://api.osv.dev/v1/vulns/"
CRITICAL_SCORE = 9.0


def load_findings(path):
    """Read the report and return its list of vulnerabilities and adverse statuses."""
    with open(path) as file:
        report = json.load(file)
    return report["vulnerabilities"], report.get("adverse_statuses", [])


def is_critical(label, score):
    """A finding is critical if its label says so or its CVSS score is 9.0 or more."""
    if label and label.lower() == "critical":
        return True
    return score is not None and score >= CRITICAL_SCORE


def fetch_json(url):
    """GET a URL and return the parsed JSON (uses GITHUB_TOKEN for GitHub if set)."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith(GITHUB_ADVISORY_URL):
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def github_severity(ghsa_id):
    """Return (label, highest CVSS score) for a GHSA id from GitHub's advisory API."""
    advisory = fetch_json(GITHUB_ADVISORY_URL + ghsa_id)
    scores = [(advisory.get("cvss") or {}).get("score")]
    for entry in (advisory.get("cvss_severities") or {}).values():
        scores.append((entry or {}).get("score"))
    scores = [score for score in scores if score]
    return advisory.get("severity"), max(scores, default=None)


def osv_severity(advisory_id):
    """Return (label, score) for a non-GHSA id from OSV, following a GHSA alias if OSV has no label."""
    vuln = fetch_json(OSV_URL + advisory_id)
    label = (vuln.get("database_specific") or {}).get("severity")
    if label:
        return label, None
    ghsa_ids = [alias for alias in vuln.get("aliases", []) if alias.startswith("GHSA-")]
    if ghsa_ids:
        return github_severity(ghsa_ids[0])
    raise LookupError(f"OSV has no severity for {advisory_id}")


def look_up(finding):
    """Return (label, score) for a finding, using a GHSA id from its id or aliases when there is one."""
    ids = [finding["id"]] + finding.get("aliases", [])
    ghsa_ids = [advisory_id for advisory_id in ids if advisory_id.startswith("GHSA-")]
    if ghsa_ids:
        return github_severity(ghsa_ids[0])
    return osv_severity(finding["id"])


def check_finding(finding, lookup=look_up):
    """Print one finding and return True if it is critical (or its lookup failed)."""
    package = finding["dependency"]
    try:
        label, score = lookup(finding)
        shown = f"{label or 'unknown'} (CVSS {score if score is not None else 'n/a'})"
        critical = is_critical(label, score)
    except Exception as error:
        shown = f"lookup failed ({error}), counted as critical"
        critical = True
    print(f"  {finding['id']}  {package['name']} {package['version']}  {shown}")
    return critical


def run(path, lookup=look_up):
    """Check every finding in the report, print a verdict and return the exit code."""
    findings, statuses = load_findings(path)
    print(f"uv audit: {len(findings)} finding(s)")
    critical = [finding for finding in findings if check_finding(finding, lookup)]
    for status in statuses:
        print(f"  status: {status['name']} is {status['status']} ({status.get('reason') or 'no reason'})")
    if critical:
        print(f"FAIL: {len(critical)} critical finding(s)")
        return 1
    print("PASS: no critical findings")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 ci/audit/uv_audit_gate.py <report.json>")
    sys.exit(run(sys.argv[1]))
