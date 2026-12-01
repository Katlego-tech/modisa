import { describe, expect, it } from "vitest";
import type { StreamEvent } from "../../src/api/types";
import { initialConversation, reduce, type ConversationState } from "../../src/state/conversation";

const run = (events: StreamEvent[], from: ConversationState = reduce(initialConversation, { type: "send", message: "hi" })) =>
  events.reduce((s, event) => reduce(s, { type: "event", event }), from);

const pending: StreamEvent = {
  type: "pending_action",
  data: { action_id: "act-1", machine_id: "ENG-1-07", ticket_id: "TK-0001", status: "PENDING", expires_at: "2026-12-01T10:05:00Z" },
};

describe("conversation", () => {
  it("conversation: pending_action then done awaiting_approval stays awaiting approval", () => {
    const s = run([
      { type: "session", data: { session_id: "s1" } },
      pending,
      { type: "done", data: { session_id: "s1", awaiting_approval: true } },
    ]);
    expect(s.phase).toBe("awaiting_approval");
    expect(reduce(s, { type: "stream_end" }).phase).toBe("awaiting_approval");
    expect(s.items.some((i) => i.kind === "pending" && i.local === "pending")).toBe(true);
  });

  it("conversation: rule comes from the refusal payload, never from token text", () => {
    const s = run([
      { type: "token", data: { text: "This is rule R9." } },
      { type: "refusal", data: { refused: true, rule: "R4", message: "Under R9 no.", source: "tool" } },
    ]);
    const refusals = s.items.filter((i) => i.kind === "refusal");
    expect(refusals).toHaveLength(1);
    expect(refusals[0]).toMatchObject({ refusal: { rule: "R4" } });
  });

  it("conversation: a null rule refusal is labelled blocked by guardrail", () => {
    const s = run([{ type: "refusal", data: { refused: true, rule: null, message: "Stopped.", source: "guardrail" } }]);
    expect(s.items.find((i) => i.kind === "refusal")).toMatchObject({ refusal: { rule: null, source: "guardrail" } });
  });

  it("conversation: model_unavailable error gives the calm unavailable state", () => {
    const s = run([{ type: "error", data: { code: "model_unavailable", message: "x" } }]);
    expect(s.phase).toBe("error");
    expect(s.items.find((i) => i.kind === "error")).toMatchObject({ error: { kind: "model_unavailable" } });
  });
  it("conversation: a guardrail block after a proposal cancels it and leaves no live control", () => {
    const s = run([
      { type: "session", data: { session_id: "s1" } },
      pending,
      { type: "refusal", data: { refused: true, rule: null, message: "Stopped.", source: "guardrail" } },
      { type: "done", data: { session_id: "s1", awaiting_approval: true } },
    ]);
    expect(s.items.find((i) => i.kind === "pending")).toMatchObject({ local: "cancelled" });
    expect(s.phase).toBe("idle");
  });

  it("conversation: a CANCELLED pending_action is shown cancelled", () => {
    const s = run([{ type: "pending_action", data: { ...(pending.data as object), status: "CANCELLED" } } as StreamEvent]);
    expect(s.items.find((i) => i.kind === "pending")).toMatchObject({ local: "cancelled" });
  });

  it("conversation: a repeat request returning the same action id adds no second control", () => {
    const first = run([pending, { type: "done", data: { session_id: "s1", awaiting_approval: true } }]);
    const again = run([pending, { type: "done", data: { session_id: "s1", awaiting_approval: true } }], reduce(first, { type: "send", message: "restart it" }));
    expect(again.items.filter((i) => i.kind === "pending")).toHaveLength(1);
    expect(again.phase).toBe("awaiting_approval");
  });
});
