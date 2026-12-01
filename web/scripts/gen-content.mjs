// Builds the Rules and Stress test page content from the public docs, so the pages are never
// retyped by hand and cannot drift from them. Runs before dev, build, typecheck and test.
//
//   docs/rules.md       -> src/content/rules.gen.json
//   docs/stress-test.md -> src/content/stress.gen.json

import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const docs = resolve(here, "../../docs");
const out = resolve(here, "../src/content");

/** Split a markdown table row into trimmed cells. */
export function cells(line) {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
}

/** The rows of the first table under a heading, as objects keyed by the header cells. */
export function tableUnder(markdown, heading) {
  const lines = markdown.split("\n");
  const start = lines.findIndex((l) => l.trim() === heading);
  if (start < 0) throw new Error(`heading not found: ${heading}`);
  const rows = [];
  let header = null;
  for (let i = start + 1; i < lines.length; i++) {
    const line = lines[i].trim();
    if (line.startsWith("#")) break;
    if (!line.startsWith("|")) {
      if (header) break;
      continue;
    }
    if (/^\|[\s:|-]+\|$/.test(line)) continue;
    const row = cells(line);
    if (!header) header = row;
    else rows.push(Object.fromEntries(header.map((h, j) => [h, row[j] ?? ""])));
  }
  if (!header) throw new Error(`no table under: ${heading}`);
  return rows;
}

/** Inline markdown is shown as plain text: drop backticks, keep the words. */
const plain = (s) => s.replace(/`([^`]*)`/g, "$1");

export function buildRules(markdown) {
  const identity = markdown.split("## The identity rule")[1]?.split("##")[0]?.trim() ?? "";
  const rows = tableUnder(markdown, "## Rules");
  const enforcedKey = Object.keys(rows[0]).find((k) => k.startsWith("enforced by"));
  const rules = rows.map((r) => {
    const status = plain(r.status);
    return {
      id: r.id,
      rule: plain(r.rule),
      covers: r["what it covers"],
      enforcedBy: plain(r[enforcedKey]),
      status,
      // "built" only when the doc's own status line starts by saying so; anything else is planned.
      built: /^(guardrail )?built\b/i.test(status),
    };
  });
  return { identity: plain(identity), rules };
}

export function buildStress(markdown) {
  const cases = tableUnder(markdown, "## Planned fixed cases").map((r) => ({
    id: r.case,
    prompt: plain(r.prompt),
    expected: plain(r["expected outcome"]),
    rule: r.rule,
    layer: plain(r["enforcing layer"]),
  }));
  const results = tableUnder(markdown, "## Results").map((r) => ({
    id: r.case,
    expected: r.expected,
    actualDecision: r["actual decision"],
    ruleCited: r["rule cited"],
    layerFired: r["enforcing layer that fired"],
    evidence: r["evidence (audit log id / trace id)"],
    variant: r["variant (harness / SDK)"],
    modelId: r["model id"],
    guardrailVersion: r["guardrail version"],
    commit: r.commit,
    date: r.date,
  }));
  return { cases, results };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  mkdirSync(out, { recursive: true });
  const rules = buildRules(readFileSync(resolve(docs, "rules.md"), "utf8"));
  const stress = buildStress(readFileSync(resolve(docs, "stress-test.md"), "utf8"));
  writeFileSync(resolve(out, "rules.gen.json"), JSON.stringify(rules, null, 2) + "\n");
  writeFileSync(resolve(out, "stress.gen.json"), JSON.stringify(stress, null, 2) + "\n");
  console.log(`content: ${rules.rules.length} rules, ${stress.cases.length} stress cases, ${stress.results.length} result rows`);
}
