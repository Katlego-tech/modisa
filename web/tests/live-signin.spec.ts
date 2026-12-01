import { expect, test } from "@playwright/test";
import { serveApi } from "./support/api";
import { stubCognito } from "./support/cognito";

// Live mode with the Cognito sign-in. cognito-idp is answered by tests/support/cognito.ts, so the
// app's real SRP library runs but nothing reaches AWS.

const PASSWORD = "correct-horse-battery";

async function fillAndSubmit(page: import("@playwright/test").Page, username: string, password: string) {
  await page.goto("/signin");
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("live sign-in: SRP sign-in, Bearer token on every API call, nothing in localStorage", async ({ page }) => {
  const logs: string[] = [];
  page.on("console", (m) => logs.push(m.text()));
  const cognito = await stubCognito(page, "ok");
  await serveApi(page);
  const auth: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/")) auth.push(r.headers()["authorization"] ?? "none");
  });

  await page.goto("/signin");
  await expect(page.getByRole("button", { name: "Continue as the demo technician" })).toHaveCount(0);
  await fillAndSubmit(page, "tech-1", PASSWORD);
  await page.waitForURL("**/tickets");
  await expect(page.getByRole("heading", { level: 1, name: "Tickets" })).toBeVisible();
  await expect(page.getByText("Demo data, not the live agent")).toHaveCount(0);

  expect(cognito.calls.map((c) => c.target)).toEqual(["InitiateAuth", "RespondToAuthChallenge"]);
  expect(cognito.calls[0]!.body).toMatchObject({ AuthFlow: "USER_SRP_AUTH", ClientId: "testclientid" });
  expect(cognito.calls.some((c) => c.raw.includes(PASSWORD))).toBe(false);
  expect(auth.length).toBeGreaterThan(0);
  expect(new Set(auth)).toEqual(new Set([`Bearer ${cognito.accessToken}`]));
  expect(await page.evaluate(() => localStorage.length)).toBe(0);
  expect(logs.some((l) => l.includes(PASSWORD))).toBe(false);

  // Sign out from the shell, and the session is gone.
  await page.getByRole("button", { name: "Sign out" }).first().click();
  await page.waitForURL("**/signin");
  await page.goto("/tickets");
  await page.waitForURL("**/signin");
});

test("live sign-in: a wrong password says so and keeps the user on the sign-in screen", async ({ page }) => {
  await stubCognito(page, "wrong_password");
  await fillAndSubmit(page, "tech-1", "not-it");
  await expect(page.getByRole("alert")).toHaveText("That username and password don't match. Check both and try again.");
  await expect(page.getByLabel("Password")).toHaveValue("");
  await expect(page.getByLabel("Password")).toBeFocused();
  await expect(page).toHaveURL(/\/signin$/);
});

test("live sign-in: a required password change gets a plain message", async ({ page }) => {
  await stubCognito(page, "new_password_required");
  await fillAndSubmit(page, "tech-2", "temporary-one");
  await expect(page.getByRole("alert")).toContainText("This account needs a new password before it can sign in.");
});

test("live sign-in: a 401 from the API signs out and says the session ended", async ({ page }) => {
  await stubCognito(page, "ok");
  await serveApi(page);
  await fillAndSubmit(page, "tech-1", PASSWORD);
  await page.waitForURL("**/tickets");
  await page.route((url) => url.pathname === "/api/fleet", (route) =>
    route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ error: "unauthorized" }) }),
  );
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Fleet", exact: true }).click();
  await page.waitForURL("**/signin");
  await expect(page.getByText("Your session ended. Sign in again to keep working.")).toBeVisible();
});
