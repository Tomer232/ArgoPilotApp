"""Tests for uv_audit_gate.py. The lookup is stubbed, so no test calls the network."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import uv_audit_gate as gate  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
SEVERITIES = {
    "GHSA-8q59-q68h-6hv4": ("critical", 9.8),
    "GHSA-3ww4-gg4f-jr7f": ("high", 8.7),
    "GHSA-gmj6-6f8f-6699": ("medium", 8.8),
}


def stub_lookup(finding):
    """Answer from the table above, the way GitHub's API would."""
    return SEVERITIES[finding["id"]]


def failing_lookup(finding):
    """Act like an advisory API that cannot be reached."""
    raise OSError("network down")


def write_report(tmp_path, findings):
    """Write a uv report with the given findings and return its path."""
    report = {"schema": {"version": "preview"}, "vulnerabilities": findings, "adverse_statuses": []}
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    return path


def test_critical_fixture_fails():
    """A report with one critical finding exits 1."""
    assert gate.run(FIXTURES / "uv-critical.json", stub_lookup) == 1


def test_high_fixture_passes():
    """A report whose worst finding is high exits 0."""
    assert gate.run(FIXTURES / "uv-high.json", stub_lookup) == 0


def test_clean_report_passes(tmp_path):
    """A report with no findings exits 0."""
    assert gate.run(write_report(tmp_path, []), stub_lookup) == 0


def test_score_alone_makes_it_critical(tmp_path):
    """A finding labelled medium but scored 9.1 counts as critical."""
    finding = {"id": "GHSA-xxxx", "aliases": [], "dependency": {"name": "pkg", "version": "1.0"}}
    path = write_report(tmp_path, [finding])
    assert gate.run(path, lambda finding: ("medium", 9.1)) == 1


def test_failed_lookup_fails_closed():
    """A lookup that fails counts as critical."""
    assert gate.run(FIXTURES / "uv-high.json", failing_lookup) == 1


def test_non_ghsa_id_uses_ghsa_alias(monkeypatch):
    """A PYSEC id with a GHSA alias is looked up on GitHub by that alias."""
    asked = []
    monkeypatch.setattr(gate, "github_severity", lambda ghsa_id: asked.append(ghsa_id) or ("high", 7.5))
    finding = {"id": "PYSEC-1", "aliases": ["CVE-1", "GHSA-abcd"], "dependency": {}}
    assert gate.look_up(finding) == ("high", 7.5)
    assert asked == ["GHSA-abcd"]


def test_osv_without_severity_or_alias_raises(monkeypatch):
    """An OSV entry with no label and no GHSA alias is a failed lookup."""
    monkeypatch.setattr(gate, "fetch_json", lambda url: {"id": "PYSEC-1", "aliases": []})
    finding = {"id": "PYSEC-1", "aliases": [], "dependency": {}}
    try:
        gate.look_up(finding)
    except LookupError:
        return
    raise AssertionError("expected LookupError")
