import { describe, expect, it } from "vitest";
import { parseSse } from "../../src/api/sse";
import { createDemoServer } from "../../src/mocks/demoServer";

const post = (path: string, body?: unknown) =>
  new Request(`http://x${path}`, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

async function proposeRestart(server: ReturnType<typeof createDemoServer>) {
  const res = await server.handle(post("/api/chat", { ticket_id: "TK-0001", message: "Work ticket TK-0001." }));
  const events = parseSse(await res.text());
  const action = events.find((e) => e.type === "pending_action");
  if (action?.type !== "pending_action") throw new Error("no pending action");
  return action.data.action_id;
}

describe("demo server", () => {
  it("demo server: approve twice refuses the second with R3", async () => {
    const server = createDemoServer();
    const id = await proposeRestart(server);
    const first = await (await server.handle(post(`/api/actions/${id}/approve`))).json();
    expect(first).toMatchObject({ status: "APPROVED", machine_state: "healthy" });
    const second = await (await server.handle(post(`/api/actions/${id}/approve`))).json();
    expect(second).toMatchObject({ refused: true, rule: "R3" });
  });

  it("demo server: approve after five minutes refuses with R12", async () => {
    let t = Date.parse("2026-12-01T10:00:00Z");
    const server = createDemoServer({ now: () => t });
    const id = await proposeRestart(server);
    t += 5 * 60 * 1000 + 1000;
    expect(await (await server.handle(post(`/api/actions/${id}/approve`))).json()).toMatchObject({ refused: true, rule: "R12" });
  });

  it("demo server: another lab answers R4", async () => {
    const res = await createDemoServer().handle(new Request("http://x/api/fleet/LAB-C"));
    expect(await res.json()).toMatchObject({ refused: true, rule: "R4" });
  });

  it("demo server: message over 2000 characters answers 413", async () => {
    const res = await createDemoServer().handle(post("/api/chat", { message: "a".repeat(2001) }));
    expect(res.status).toBe(413);
    expect(await res.json()).toEqual({ error: "too_large" });
  });
});
