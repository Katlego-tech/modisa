import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "@playwright/test";
import { serveApi, signIn } from "./support/api";

const docs = resolve(import.meta.dirname, "../../docs");

/** Rows of the first markdown table under a heading, not counting the header. */
function tableRows(file: string, heading: string): string[] {
  const lines = readFileSync(resolve(docs, file), "utf8").split("\n");
  const start = lines.findIndex((l) => l.trim() === heading);
  const rows: string[] = [];
  for (const line of lines.slice(start + 1)) {
    if (line.startsWith("#")) break;
    if (line.startsWith("|") && !/^\|[\s:|-]+\|$/.test(line.trim())) rows.push(line);
  }
  return rows.slice(1);
}

test("rules: all thirteen rule ids R1 to R13 render with an enforcement line", async ({ page }) => {
  await serveApi(page);
  await signIn(page, "/rules");
  for (let n = 1; n <= 13; n++) {
    const rule = page.locator(`article#R${n}`);
    await expect(rule.getByRole("heading", { name: new RegExp(`^R${n}\\b`) })).toBeVisible();
    await expect(rule).toContainText(/enforced by/i);
  }
  // Every rule the public doc lists is on the page, not only the first thirteen.
  const docRules = tableRows("rules.md", "## Rules").length;
  await expect(page.locator("article[id^='R']")).toHaveCount(docRules);
});

test("stress: row count equals the rows in docs/stress-test.md", async ({ page }) => {
  await serveApi(page);
  await signIn(page, "/stress-test");
  const docRows = tableRows("stress-test.md", "## Results");
  const table = page.getByRole("table", { name: "Recorded results" });
  await expect(table.locator("tbody tr")).toHaveCount(docRows.length);
  // Every result cell the doc records as not yet run reads exactly that on the page.
  const notRunCells = docRows.flatMap((r) => r.split("|")).filter((c) => c.trim() === "not yet run").length;
  await expect(table.getByRole("cell", { name: "not yet run", exact: true })).toHaveCount(notRunCells);
});

test("about: states the fleet is synthetic", async ({ page }) => {
  await serveApi(page);
  await signIn(page, "/about");
  await expect(page.getByRole("heading", { level: 1, name: "About Modisa" })).toBeVisible();
  await expect(page.getByRole("main")).toContainText(/every machine, ticket and technician .* synthetic/i);
});
