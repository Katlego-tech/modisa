// Answers every /api request the app makes with the demo engine, run here in the test process,
// and records each request so a test can count them. The app under test uses its live API
// client, so these tests exercise the real requests and the real stream parsing.

import type { Page } from "@playwright/test";
import { createDemoServer } from "../../src/mocks/demoServer";

export interface SeenRequest {
  method: string;
  path: string;
  body: unknown;
}

export interface ServeOptions {
  /** Hold each approve and decline response this long, to see the in-flight state. */
  actionDelayMs?: number;
  /** Replace the scripted stream for one ticket with these raw SSE events. */
  chatOverride?: (body: { ticket_id?: string; message: string }) => string | null;
}

export async function serveApi(page: Page, options: ServeOptions = {}) {
  const server = createDemoServer();
  const seen: SeenRequest[] = [];

  // Only the API: the dev server also serves modules from paths such as /src/api/client.ts.
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const raw = req.postData();
    const body = raw ? JSON.parse(raw) : null;
    seen.push({ method: req.method(), path: url.pathname + url.search, body });

    if (options.chatOverride && req.method() === "POST" && url.pathname === "/api/chat") {
      const sse = options.chatOverride(body);
      if (sse !== null) {
        await route.fulfill({ status: 200, headers: { "content-type": "text/event-stream" }, body: sse });
        return;
      }
    }
    if (options.actionDelayMs && /\/api\/actions\/[^/]+\/(approve|decline)$/.test(url.pathname)) {
      await new Promise((r) => setTimeout(r, options.actionDelayMs));
    }

    const res = await server.handle(
      new Request(url.toString(), {
        method: req.method(),
        headers: { "content-type": "application/json" },
        body: raw ?? undefined,
      }),
    );
    await route.fulfill({
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") ?? "application/json" },
      body: await res.text(),
    });
  });

  return { seen };
}

/** The signed-out state comes first; the demo technician is chosen on the sign-in screen. */
export async function signIn(page: Page, path = "/tickets") {
  await page.goto("/signin");
  await page.getByRole("button", { name: "Continue as the demo technician" }).click();
  await page.waitForURL("**/tickets");
  if (path !== "/tickets") await page.goto(path);
}

/** Open a ticket from the queue and ask Modisa to work it. */
export async function workTicket(page: Page, ticketId: string) {
  await page.getByRole("link", { name: new RegExp(ticketId) }).first().click();
  await page.getByRole("button", { name: "Work this ticket with Modisa" }).click();
}

/** Format events the way the invoke function does. */
export function sse(events: Array<[string, unknown]>): string {
  return events.map(([type, data]) => `event: ${type}\ndata: ${JSON.stringify(data)}\n\n`).join("");
}
