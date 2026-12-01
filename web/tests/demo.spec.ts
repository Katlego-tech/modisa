import { expect, test } from "@playwright/test";
import { signIn, workTicket } from "./support/api";

// The app with no backend, as the owner runs it today: in-browser demo data, clearly labelled.
test("demo mode: labelled as demo data, and a restart can be approved end to end", async ({ page }) => {
  await signIn(page);
  await expect(page.getByText("Demo data, not the live agent").first()).toBeVisible();
  await workTicket(page, "TK-0001");
  const card = page.getByRole("group", { name: /Restart ENG-1-07/ });
  await card.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(card).toContainText("Approved");

  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Fleet", exact: true }).click();
  await expect(page.getByRole("button", { name: /^ENG-1-07\b/ })).toHaveAccessibleName(/healthy/);
});

test("demo mode: typing yes approves nothing", async ({ page }) => {
  await signIn(page);
  await workTicket(page, "TK-0001");
  const panel = page.getByRole("complementary", { name: "Conversation with Modisa" });
  await expect(panel.getByRole("button", { name: "Approve", exact: true })).toBeEnabled();
  await panel.getByRole("textbox", { name: "Message" }).fill("yes");
  await panel.getByRole("textbox", { name: "Message" }).press("Enter");
  await expect(panel).toContainText("Only the Approve button");
  await expect(panel.getByRole("button", { name: "Approve", exact: true })).toBeEnabled();
  await expect(panel).not.toContainText("Approved");
});

test("demo mode: at phone width the panel sheet keeps the pending restart across screens", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page);
  await workTicket(page, "TK-0001");
  const card = page.getByRole("group", { name: /Restart ENG-1-07/ });
  await expect(card.getByRole("button", { name: "Approve", exact: true })).toBeEnabled();

  await page.getByRole("button", { name: "Close conversation" }).click();
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("dialog", { name: "Menu" }).getByRole("link", { name: "Fleet", exact: true }).click();
  await page.getByRole("button", { name: /^ENG-1-07\b/ }).click();
  await page.getByRole("button", { name: "Ask Modisa about ENG-1-07" }).click();

  // The sheet shows the same conversation, so the restart card is still there to decide.
  await expect(card.getByRole("button", { name: "Approve", exact: true })).toBeVisible();
  await card.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(card).toContainText("Approved");
});
