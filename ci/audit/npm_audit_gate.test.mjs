// Tests for npm_audit_gate.mjs. The lookup is stubbed, so no test calls the network.

import { test } from "node:test";
import assert from "node:assert/strict";
import { writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { advisoryId, isCritical, loadFindings, lookUp, run } from "./npm_audit_gate.mjs";

const fixtures = new URL("./fixtures/", import.meta.url).pathname;
const noLookup = async () => {
  throw new Error("lookup should not be called");
};

/** Write an npm v2 report with one advisory for package "pkg" and return its path. */
function reportWith(advisory) {
  const report = {
    auditReportVersion: 2,
    vulnerabilities: { pkg: { name: "pkg", via: [{ name: "pkg", range: "<2", ...advisory }] } },
  };
  const path = join(mkdtempSync(join(tmpdir(), "npm-gate-")), "report.json");
  writeFileSync(path, JSON.stringify(report));
  return path;
}

test("critical fixture fails", async () => {
  assert.equal(await run(join(fixtures, "npm-critical.json"), noLookup), 1);
});

test("high fixture passes", async () => {
  assert.equal(await run(join(fixtures, "npm-high.json"), noLookup), 0);
});

test("npm audit's own error report fails (QA-3)", async () => {
  // What `npm audit --json` writes when it cannot reach the registry: no findings, but no audit either.
  const path = join(mkdtempSync(join(tmpdir(), "npm-gate-")), "report.json");
  writeFileSync(path, JSON.stringify({ error: { code: "ECONNREFUSED", summary: "request to registry failed" } }));
  assert.equal(await run(path, noLookup), 1);
  assert.throws(() => loadFindings(path), /not an npm audit report: request to registry failed/);
});

test("a report without auditReportVersion 2 fails", async () => {
  const path = join(mkdtempSync(join(tmpdir(), "npm-gate-")), "report.json");
  writeFileSync(path, JSON.stringify({ vulnerabilities: {} }));
  assert.equal(await run(path, noLookup), 1);
});

test("clean report passes", async () => {
  const path = join(mkdtempSync(join(tmpdir(), "npm-gate-")), "report.json");
  writeFileSync(path, JSON.stringify({ auditReportVersion: 2, vulnerabilities: {} }));
  assert.equal(await run(path, noLookup), 0);
});

test("a score of 9.0 alone is critical", async () => {
  const path = reportWith({ severity: "high", cvss: { score: 9.0 } });
  assert.equal(await run(path, noLookup), 1);
});

test("no severity and no score: looked up by GHSA id", async () => {
  const asked = [];
  const lookup = async (id) => {
    asked.push(id);
    return { label: "critical", score: null };
  };
  const path = reportWith({ url: "https://github.com/advisories/GHSA-aaaa-bbbb-cccc", cvss: { score: 0 } });
  assert.equal(await run(path, lookup), 1);
  assert.deepEqual(asked, ["GHSA-aaaa-bbbb-cccc"]);
});

test("a failed lookup fails closed", async () => {
  const lookup = async () => {
    throw new Error("network down");
  };
  const path = reportWith({ url: "https://github.com/advisories/GHSA-aaaa-bbbb-cccc" });
  assert.equal(await run(path, lookup), 1);
});

test("9.0 is critical, 8.9 is not; the label counts in any case", () => {
  assert.equal(isCritical(null, 9.0), true);
  assert.equal(isCritical("high", 8.9), false);
  assert.equal(isCritical("CRITICAL", null), true);
  assert.equal(isCritical(undefined, undefined), false);
});

test("a high finding scored 8.9 passes", async () => {
  assert.equal(await run(reportWith({ severity: "high", cvss: { score: 8.9 } }), noLookup), 0);
});

test("a string in `via` only points at another package and is not a finding", () => {
  const report = { auditReportVersion: 2, vulnerabilities: { a: { via: ["b"] }, b: { via: [{ name: "b", severity: "low" }] } } };
  const path = join(mkdtempSync(join(tmpdir(), "npm-gate-")), "report.json");
  writeFileSync(path, JSON.stringify(report));
  assert.deepEqual(loadFindings(path), [{ name: "b", severity: "low" }]);
});

test("an advisory with no GHSA url is named by its npm source number", () => {
  assert.equal(advisoryId({ source: 1096727 }), "1096727");
});

/** Replace fetch for one test with one that answers `body` with `status`, and remember the URLs. */
function stubFetch(t, body, status = 200) {
  const asked = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    asked.push(url);
    return new Response(JSON.stringify(body), { status });
  });
  return asked;
}

test("lookUp on GitHub takes the highest positive score", async (t) => {
  stubFetch(t, { severity: "high", cvss: { score: 0 }, cvss_severities: { v3: { score: 9.1 }, v4: null } });
  assert.deepEqual(await lookUp("GHSA-aaaa"), { label: "high", score: 9.1 });
});

test("lookUp on GitHub with only zero scores gives no score", async (t) => {
  stubFetch(t, { severity: "moderate", cvss: { score: 0 } });
  assert.deepEqual(await lookUp("GHSA-aaaa"), { label: "moderate", score: null });
});

test("lookUp sends other ids to OSV and uses its label", async (t) => {
  const asked = stubFetch(t, { database_specific: { severity: "CRITICAL" } });
  assert.deepEqual(await lookUp("1096727"), { label: "CRITICAL", score: null });
  assert.deepEqual(asked, ["https://api.osv.dev/v1/vulns/1096727"]);
});

test("lookUp fails on an OSV entry with no label, and on an HTTP error", async (t) => {
  stubFetch(t, {});
  await assert.rejects(lookUp("1096727"), /no severity/);
  t.mock.restoreAll();
  stubFetch(t, {}, 403);
  await assert.rejects(lookUp("GHSA-aaaa"), /HTTP 403/);
});
