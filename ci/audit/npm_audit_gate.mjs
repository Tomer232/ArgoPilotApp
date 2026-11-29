// Fail the job only when an `npm audit --json` report (version 2) has a critical finding.
//
// Usage: node ci/audit/npm_audit_gate.mjs <report.json>
//
// A finding is one advisory object in a package's `via` list (strings in `via`
// only point at another package). npm gives each advisory a severity; one with
// no severity and no CVSS score is looked up by its GHSA id, and a failed
// lookup counts as critical, so the gate fails closed.

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const GITHUB_ADVISORY_URL = "https://api.github.com/advisories/";
const OSV_URL = "https://api.osv.dev/v1/vulns/";
const CRITICAL_SCORE = 9.0;

/**
 * Read the report and return its advisories, one per (advisory, package).
 * Throws if the file is not a real audit report (npm audit itself failed, e.g. no network):
 * then it has an `error` and no `auditReportVersion`, and "0 findings" would be a lie.
 */
export function loadFindings(path) {
  const report = JSON.parse(readFileSync(path, "utf8"));
  if (report.error || report.auditReportVersion !== 2) {
    throw new Error(`not an npm audit report: ${report.error?.summary ?? "no auditReportVersion 2"}`);
  }
  const findings = [];
  for (const pkg of Object.values(report.vulnerabilities ?? {})) {
    for (const via of pkg.via) {
      if (typeof via === "object") findings.push(via);
    }
  }
  return findings;
}

/** A finding is critical if its label says so or its CVSS score is 9.0 or more. */
export function isCritical(label, score) {
  if (label && label.toLowerCase() === "critical") return true;
  return typeof score === "number" && score >= CRITICAL_SCORE;
}

/** Return the advisory id (GHSA-...) from the finding's URL, or its npm source number. */
export function advisoryId(finding) {
  const match = /GHSA-[\w-]+/.exec(finding.url ?? "");
  return match ? match[0] : String(finding.source);
}

/** GET a URL and return the parsed JSON (uses GITHUB_TOKEN for GitHub if set). */
async function fetchJson(url) {
  const headers = { Accept: "application/json" };
  if (process.env.GITHUB_TOKEN && url.startsWith(GITHUB_ADVISORY_URL)) {
    headers.Authorization = `Bearer ${process.env.GITHUB_TOKEN}`;
  }
  const response = await fetch(url, { headers, signal: AbortSignal.timeout(10000) });
  if (!response.ok) throw new Error(`HTTP ${response.status} from ${url}`);
  return response.json();
}

/** Look an id up: GitHub's advisory API for GHSA ids, OSV otherwise. Returns { label, score }. */
export async function lookUp(id) {
  if (id.startsWith("GHSA-")) {
    const advisory = await fetchJson(GITHUB_ADVISORY_URL + id);
    const scores = [advisory.cvss?.score];
    for (const entry of Object.values(advisory.cvss_severities ?? {})) scores.push(entry?.score);
    const positive = scores.filter((score) => score > 0);
    return { label: advisory.severity, score: positive.length ? Math.max(...positive) : null };
  }
  const vuln = await fetchJson(OSV_URL + id);
  const label = vuln.database_specific?.severity;
  if (!label) throw new Error(`OSV has no severity for ${id}`);
  return { label, score: null };
}

/** Return { label, score } from the report, or from a lookup when the report has neither. */
async function severityOf(finding, lookup) {
  const score = finding.cvss?.score > 0 ? finding.cvss.score : null;
  if (finding.severity || score !== null) return { label: finding.severity, score };
  return lookup(advisoryId(finding));
}

/** Print one finding and return true if it is critical (or its lookup failed). */
export async function checkFinding(finding, lookup = lookUp) {
  let shown;
  let critical;
  try {
    const { label, score } = await severityOf(finding, lookup);
    shown = `${label || "unknown"} (CVSS ${score ?? "n/a"})`;
    critical = isCritical(label, score);
  } catch (error) {
    shown = `lookup failed (${error.message}), counted as critical`;
    critical = true;
  }
  console.log(`  ${advisoryId(finding)}  ${finding.name} ${finding.range}  ${shown}`);
  return critical;
}

/** Check every finding in the report, print a verdict and return the exit code. */
export async function run(path, lookup = lookUp) {
  let findings;
  try {
    findings = loadFindings(path);
  } catch (error) {
    console.log(`FAIL: ${error.message}`); // fail closed: no report means no proof
    return 1;
  }
  console.log(`npm audit: ${findings.length} finding(s)`);
  let criticalCount = 0;
  for (const finding of findings) {
    if (await checkFinding(finding, lookup)) criticalCount += 1;
  }
  if (criticalCount > 0) {
    console.log(`FAIL: ${criticalCount} critical finding(s)`);
    return 1;
  }
  console.log("PASS: no critical findings");
  return 0;
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (process.argv.length !== 3) {
    console.error("usage: node ci/audit/npm_audit_gate.mjs <report.json>");
    process.exit(2);
  }
  process.exitCode = await run(process.argv[2]);
}
