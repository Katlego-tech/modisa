import { expect, test } from "@playwright/test";
import { serveApi, signIn, workTicket } from "./support/api";

test("fleet: shows the Synthetic fleet badge", async ({ page }) => {
  await serveApi(page);
  await signIn(page, "/fleet");
  await expect(page.getByRole("heading", { level: 1, name: "Fleet" })).toBeVisible();
  await expect(page.getByText("Synthetic fleet", { exact: true }).first()).toBeVisible();
});

test("fleet: only the signed-in technician's labs appear", async ({ page }) => {
  const { seen } = await serveApi(page);
  await signIn(page, "/fleet");
  const labs = page.getByRole("region", { name: /^Lab LAB-/ });
  await expect(labs).toHaveCount(2);
  await expect(page.getByRole("region", { name: "Lab LAB-A" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Lab LAB-B" })).toBeVisible();
  await expect(page.getByText("LAB-C")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^ENG-3-/ })).toHaveCount(0);
  // The labs come from the API, which answers for the signed-in technician only.
  expect(seen.some((r) => r.method === "GET" && r.path === "/api/fleet")).toBe(true);
});

test("fleet: a machine goes frozen to restarting to healthy after Approve", async ({ page }) => {
  await serveApi(page, { actionDelayMs: 1500 });
  await signIn(page);
  await workTicket(page, "TK-0001");
  const card = page.getByRole("group", { name: /Restart ENG-1-07/ });
  await expect(card.getByRole("button", { name: "Approve", exact: true })).toBeEnabled();

  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Fleet", exact: true }).click();
  const machine = page.getByRole("button", { name: /^ENG-1-07\b/ });
  await expect(machine).toHaveAccessibleName(/frozen/);

  await card.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(machine).toHaveAccessibleName(/restarting/);
  await expect(machine).toHaveAccessibleName(/healthy/, { timeout: 10_000 });

  await machine.click();
  await expect(page.getByRole("region", { name: "Vitals for ENG-1-07" })).toContainText("Healthy");
});
