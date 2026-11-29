// Tests for npm_audit_gate.mjs. The lookup is stubbed, so no test calls the network.

import { test } from "node:test";
import assert from "node:assert/strict";
import { writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { run } from "./npm_audit_gate.mjs";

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
