import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { buildRules, tableUnder } from "../../scripts/gen-content.mjs";

describe("content", () => {
  it("content: every rule in docs/rules.md is generated, built only where the doc says built", () => {
    const md = readFileSync(resolve(import.meta.dirname, "../../../docs/rules.md"), "utf8");
    const { rules } = buildRules(md);
    const docRows = tableUnder(md, "## Rules");
    expect(rules.map((r) => r.id)).toEqual(docRows.map((r) => r.id));
    for (const rule of rules) {
      const row = docRows.find((r) => r.id === rule.id)!;
      expect(rule.built).toBe(/^(guardrail )?built\b/i.test((row.status ?? "").replace(/`/g, "")));
    }
  });
});
