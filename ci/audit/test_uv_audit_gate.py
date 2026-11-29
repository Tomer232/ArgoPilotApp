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


def test_critical_boundary():
    """9.0 is critical, 8.9 is not; the label counts in any case; nothing at all is not critical."""
    assert gate.is_critical(None, 9.0) is True
    assert gate.is_critical("high", 8.9) is False
    assert gate.is_critical("CRITICAL", None) is True
    assert gate.is_critical(None, None) is False


def test_github_severity_takes_the_highest_score(monkeypatch):
    """The highest of `cvss` and every `cvss_severities` entry wins; empty entries are skipped."""
    advisory = {"severity": "high", "cvss": {"score": 7.5}, "cvss_severities": {"v3": {"score": 9.8}, "v4": None}}
    monkeypatch.setattr(gate, "fetch_json", lambda url: advisory)
    assert gate.github_severity("GHSA-abcd") == ("high", 9.8)


def test_github_severity_with_no_scores(monkeypatch):
    """An advisory with no score at all gives its label and None."""
    monkeypatch.setattr(gate, "fetch_json", lambda url: {"severity": "moderate", "cvss": None})
    assert gate.github_severity("GHSA-abcd") == ("moderate", None)


def test_osv_label_is_used(monkeypatch):
    """A non-GHSA id with no GHSA alias is looked up on OSV, and OSV's own label is used."""
    asked = []

    def osv(url):
        """Answer like OSV, and remember the URL."""
        asked.append(url)
        return {"database_specific": {"severity": "CRITICAL"}}

    monkeypatch.setattr(gate, "fetch_json", osv)
    assert gate.look_up({"id": "PYSEC-1", "aliases": ["CVE-1"]}) == ("CRITICAL", None)
    assert asked == [gate.OSV_URL + "PYSEC-1"]


def test_adverse_status_is_printed_and_never_fails(tmp_path, capsys):
    """A yanked package is shown in the log, but alone it passes."""
    report = {"vulnerabilities": [], "adverse_statuses": [{"name": "pkg", "status": "yanked", "reason": None}]}
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report))
    assert gate.run(path, stub_lookup) == 0
    assert "pkg is yanked (no reason)" in capsys.readouterr().out


def test_token_is_sent_to_github_only(monkeypatch):
    """GITHUB_TOKEN goes with GitHub lookups, never to OSV."""
    sent = {}

    class FakeAnswer:
        """A urlopen answer holding `{}`."""

        def __enter__(self):
            """Act as the open response."""
            return self

        def __exit__(self, *args):
            """Nothing to close."""

        def read(self):
            """The body."""
            return b"{}"

    def fake_urlopen(request, timeout):
        """Remember the Authorization header for each URL."""
        sent[request.full_url] = request.get_header("Authorization")
        return FakeAnswer()

    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    monkeypatch.setattr(gate.urllib.request, "urlopen", fake_urlopen)
    gate.fetch_json(gate.GITHUB_ADVISORY_URL + "GHSA-abcd")
    gate.fetch_json(gate.OSV_URL + "PYSEC-1")
    assert sent == {gate.GITHUB_ADVISORY_URL + "GHSA-abcd": "Bearer t0ken", gate.OSV_URL + "PYSEC-1": None}
