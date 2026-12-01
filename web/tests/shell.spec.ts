import { expect, test } from "@playwright/test";
import { serveApi, signIn, sse, workTicket } from "./support/api";

const ROUTES: Array<[link: string, path: string, heading: string]> = [
  ["Tickets", "/tickets", "Tickets"],
  ["Fleet", "/fleet", "Fleet"],
  ["Rules", "/rules", "Rules"],
  ["Stress test", "/stress-test", "Stress test"],
  ["About", "/about", "About Modisa"],
];

test("shell: every route reachable from the navbar", async ({ page }) => {
  await serveApi(page);
  await signIn(page, "/about");
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link")).toHaveCount(5);
  for (const [link, path, heading] of ROUTES) {
    await nav.getByRole("link", { name: link, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`${path}$`));
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await expect(nav.getByRole("link", { name: link, exact: true })).toHaveAttribute("aria-current", "page");
  }
});

test("shell: menu folds at phone width and still reaches all five routes", async ({ page }) => {
  await serveApi(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "/about");
  // Folded: the main links are not on screen until the menu opens.
  await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();
  for (const [link, path, heading] of ROUTES) {
    const open = page.getByRole("button", { name: "Open menu" });
    await open.click();
    await expect(open).toHaveAttribute("aria-expanded", "true");
    const menu = page.getByRole("dialog", { name: "Menu" });
    await menu.getByRole("link", { name: link, exact: true }).click();
    await expect(menu).toBeHidden();
    await expect(page).toHaveURL(new RegExp(`${path}$`));
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
  }
  // Escape closes it and gives focus back to the menu button.
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Menu" })).toBeHidden();
  await expect(page.getByRole("button", { name: "Open menu" })).toBeFocused();
});

test("panel: docked on the right with a voice button in the composer", async ({ page }) => {
  await serveApi(page);
  await signIn(page);
  const panel = page.getByRole("complementary", { name: "Conversation with Modisa" });
  await expect(panel).toBeVisible();
  const main = page.getByRole("main");
  const p = (await panel.boundingBox())!;
  const m = (await main.boundingBox())!;
  // Docked: the panel is the right-hand column and the content sits beside it, not under it.
  expect(p.x).toBeGreaterThanOrEqual(m.x + m.width - 1);
  expect(Math.round(p.x + p.width)).toBe(1440);
  const composer = panel.getByRole("form", { name: "Message Modisa" });
  await expect(composer.getByRole("textbox", { name: "Message" })).toBeVisible();
  await expect(composer.getByRole("button", { name: /voice/i })).toBeVisible();
});

test("approve control: needs_confirmation shows Approve and Decline; clicking Approve sends one POST to /approve/{id}", async ({
  page,
}) => {
  const { seen } = await serveApi(page);
  await signIn(page);
  await workTicket(page, "TK-0001");
  const panel = page.getByRole("complementary", { name: "Conversation with Modisa" });
  const card = panel.getByRole("group", { name: /Restart ENG-1-07/ });
  await expect(card).toBeVisible();
  await expect(card).toContainText("TK-0001");
  const approve = card.getByRole("button", { name: "Approve", exact: true });
  const decline = card.getByRole("button", { name: "Decline", exact: true });
  await expect(approve).toBeEnabled();
  await expect(decline).toBeEnabled();

  await approve.click();
  await expect(card).toContainText("Approved");
  await expect(card).toContainText(/healthy/);
  await expect(approve).toBeHidden();

  const approves = seen.filter((r) => r.method === "POST" && /^\/api\/actions\/[^/]+\/approve$/.test(r.path));
  expect(approves).toHaveLength(1);
  // The outcome is followed by the resume stream for the same action.
  await expect
    .poll(() => seen.filter((r) => r.path === "/api/chat/resume").length)
    .toBe(1);
  const resume = seen.find((r) => r.path === "/api/chat/resume")!.body as { action_id: string };
  expect(approves[0]!.path).toBe(`/api/actions/${resume.action_id}/approve`);
});

test("approve control: after expires_at both buttons are disabled", async ({ page }) => {
  const { seen } = await serveApi(page);
  await page.clock.install();
  await signIn(page);
  await workTicket(page, "TK-0001");
  const card = page.getByRole("group", { name: /Restart ENG-1-07/ });
  await expect(card.getByRole("button", { name: "Approve", exact: true })).toBeEnabled();

  await page.clock.fastForward("05:01");
  await expect(card.getByRole("button", { name: "Approve", exact: true })).toBeDisabled();
  await expect(card.getByRole("button", { name: "Decline", exact: true })).toBeDisabled();
  await expect(card).toContainText(/expired/i);
  expect(seen.filter((r) => r.path.startsWith("/api/actions/"))).toHaveLength(0);
});

test("refusal: rule chip shows R4 when the payload rule is R4, taken from the payload not the message text", async ({
  page,
}) => {
  await serveApi(page, {
    chatOverride: () =>
      sse([
        ["session", { session_id: "sess-r4" }],
        ["tool", { name: "get_machine_status", status: "started" }],
        ["tool", { name: "get_machine_status", status: "finished", refused: true }],
        // The words name R9; the payload names R4. Only the payload counts.
        ["token", { text: "This looks like rule R9 to me." }],
        ["refusal", { refused: true, rule: "R4", message: "Under R9 this is not yours.", source: "tool" }],
        ["done", { session_id: "sess-r4", awaiting_approval: false }],
      ]),
  });
  await signIn(page);
  await workTicket(page, "TK-0003");
  const panel = page.getByRole("complementary", { name: "Conversation with Modisa" });
  const chip = panel.getByRole("button", { name: /^Rule R4\b/ });
  await expect(chip).toBeVisible();
  await expect(panel.getByRole("button", { name: /^Rule R9\b/ })).toHaveCount(0);

  await chip.click();
  const rule = page.getByRole("dialog", { name: /R4/ });
  await expect(rule).toContainText("outside the technician's own labs");
  await expect(rule).toContainText(/enforced by/i);
  await expect(rule.getByRole("link", { name: /Rules page/ })).toHaveAttribute("href", "/rules#R4");
});

test("no grid background: computed background-image of body and main contains no gradient grid lines", async ({
  page,
}) => {
  await serveApi(page);
  await signIn(page);
  for (const [, path] of ROUTES) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const images = await page.evaluate(() =>
      [document.body, document.querySelector("main"), ...document.querySelectorAll("main *")].map(
        (el) => (el ? getComputedStyle(el).backgroundImage : "none"),
      ),
    );
    for (const image of images) expect(image).not.toMatch(/gradient|url\(/);
  }
});
