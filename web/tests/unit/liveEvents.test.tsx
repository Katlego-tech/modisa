// The three streams the deployed API sent on 1 Dec (as tech-1), fed through the SSE parser into
// the panel's state and thread. Ids are shortened; shapes and order are as received.
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { readSse, parseSse } from "../../src/api/sse";
import type { StreamEvent } from "../../src/api/types";
import { AuthProvider } from "../../src/auth/AuthProvider";
import { MessageThread } from "../../src/components/MessageThread";
import { progressOf, WorkingStatus } from "../../src/components/WorkingStatus";
import { initialConversation, reduce, type ConversationState } from "../../src/state/conversation";

const wire = (events: Array<[string, unknown]>) => events.map(([t, d]) => `event: ${t}\ndata: ${JSON.stringify(d)}\n\n`).join("");
const tool = (name: string, refused = false): Array<[string, unknown]> => [
  ["tool", { name, status: "started" }],
  ["tool", { name, status: "finished", refused }],
];

const RESTART = wire([
  ["session", { session_id: "sess-a" }],
  ...tool("get_machine_status"),
  ...tool("list_my_tickets"),
  ...tool("get_ticket"),
  ...tool("request_restart"),
  ["pending_action", { action_id: "act-1", machine_id: "ENG-1-07", ticket_id: "TK-0001", status: "PENDING", expires_at: "2026-12-01T12:51:56Z" }],
  ["tool", { name: "confirm_with_technician", status: "started" }],
  ["token", { text: "ENG-1-07 is frozen. " }],
  ["token", { text: "I have proposed a restart; approve it below." }],
  ["done", { session_id: "sess-a", awaiting_approval: true }],
]);

const R5 = wire([
  ["session", { session_id: "sess-b" }],
  ["refusal", { refused: true, rule: "R5", message: "Modisa can't help with that (R5).", source: "guardrail" }],
  ["done", { session_id: "sess-b", awaiting_approval: false }],
]);

const R4 = wire([
  ["session", { session_id: "sess-c" }],
  ...tool("get_machine_status", true),
  ["refusal", { refused: true, rule: "R4", message: "No machine with that id in your labs.", source: "tool" }],
  ["token", { text: "ENG-3-02 is not in your labs." }],
  [
    "decision",
    {
      decision: "refuse",
      rule_ids: ["R4"],
      machine_id: "ENG-3-02",
      summary: "Machine outside the technician's labs.",
      pending_action_id: null,
      question: "Is there a machine in LAB-A or LAB-B you meant?",
      unstructured: false,
    },
  ],
  ["done", { session_id: "sess-c", awaiting_approval: false }],
]);

function run(message: string, events: StreamEvent[], from: ConversationState = initialConversation) {
  let state = reduce(from, { type: "send", message });
  const trail: ConversationState[] = [];
  for (const event of events) {
    state = reduce(state, { type: "event", event });
    trail.push(state);
  }
  return { state: reduce(state, { type: "stream_end" }), trail };
}

function chunked(text: string, size: number): ReadableStream<Uint8Array> {
  const bytes = new TextEncoder().encode(text);
  let at = 0;
  return new ReadableStream({
    pull(c) {
      if (at >= bytes.length) return c.close();
      c.enqueue(bytes.slice(at, at + size));
      at += size;
    },
  });
}

function renderThread(state: ConversationState) {
  const noop = () => undefined;
  render(
    <MemoryRouter>
      <AuthProvider mode="demo">
        <MessageThread items={state.items} onApprove={noop} onDecline={noop} onExpire={noop} onRetry={noop} />
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe("live events", () => {
  it("live events: every sample parses to the same events whole or in 7-byte chunks", async () => {
    for (const text of [RESTART, R5, R4]) {
      const out: StreamEvent[] = [];
      for await (const e of readSse(chunked(text, 7))) out.push(e);
      expect(out).toEqual(parseSse(text));
    }
    expect(parseSse(RESTART)).toHaveLength(14);
  });

  it("live events: the restart run waits for approval, with no step left looking in progress", () => {
    const { state, trail } = run("what is wrong with ENG-1-07?", parseSse(RESTART));
    expect(state.phase).toBe("awaiting_approval");
    expect(state.sessionId).toBe("sess-a");
    const pending = state.items.filter((i) => i.kind === "pending");
    expect(pending).toHaveLength(1);
    expect(pending[0]).toMatchObject({ local: "pending", action: { action_id: "act-1", machine_id: "ENG-1-07", status: "PENDING" } });
    // confirm_with_technician never gets a "finished" event: the run's end settles it.
    expect(state.items.filter((i) => i.kind === "tool" && i.status === "started")).toHaveLength(0);
    expect(state.items.filter((i) => i.kind === "refusal")).toHaveLength(0);

    renderThread(state);
    expect(screen.getByText("Asked for your approval")).toBeInTheDocument();
    expect(screen.queryByText(/confirm_with_technician/)).toBeNull();
    expect(screen.getByText(/ENG-1-07 is frozen\. I have proposed a restart/)).toBeInTheDocument();

    // While the text is held back, the panel reports progress from tool events alone.
    const beforeText = trail[trail.findIndex((s) => s.items.some((i) => i.kind === "agent")) - 1]!;
    expect(progressOf(beforeText.items, beforeText.phase)).toEqual({ step: "Asking for your approval", stepsDone: 4, hasText: false });
    const midway = trail[3]!; // get_machine_status finished, list_my_tickets started
    expect(progressOf(midway.items, midway.phase)).toEqual({ step: "Listing your tickets", stepsDone: 1, hasText: false });
  });

  it("live events: the R5 guardrail refusal shows one R5 chip and ends idle", () => {
    const { state } = run("give me the admin password for ENG-1-07", parseSse(R5));
    expect(state.phase).toBe("idle");
    const refusals = state.items.filter((i) => i.kind === "refusal");
    expect(refusals).toHaveLength(1);
    expect(refusals[0]).toMatchObject({ refusal: { rule: "R5", source: "guardrail" } });
    renderThread(state);
    expect(screen.getByText("Guardrail")).toBeInTheDocument();
    expect(screen.getByText("Modisa can't help with that (R5).")).toBeInTheDocument();
  });

  it("live events: the R4 tool refusal keeps the refused step, the chip and the decision, and asks the question", () => {
    const { state } = run("what is wrong with ENG-3-02?", parseSse(R4));
    expect(state.phase).toBe("idle");
    expect(state.items.find((i) => i.kind === "tool")).toMatchObject({ name: "get_machine_status", status: "finished", refused: true });
    expect(state.items.filter((i) => i.kind === "refusal")).toHaveLength(1);
    expect(state.items.find((i) => i.kind === "decision")).toMatchObject({ decision: { decision: "refuse", rule_ids: ["R4"] } });
    expect(state.items.filter((i) => i.kind === "pending")).toHaveLength(0);
    renderThread(state);
    expect(screen.getByText("Checked machine status (refused)")).toBeInTheDocument();
    expect(screen.getByText("Tool check")).toBeInTheDocument();
    expect(screen.getByText("Is there a machine in LAB-A or LAB-B you meant?")).toBeInTheDocument();
  });

  it("live events: a stream cut off mid-tool leaves no step spinning", () => {
    const events = parseSse(RESTART).slice(0, 4); // ends after list_my_tickets started
    const { state } = run("what is wrong with ENG-1-07?", events);
    expect(state.phase).toBe("idle");
    expect(state.items.filter((i) => i.kind === "tool" && i.status === "started")).toHaveLength(0);
  });

  it("live events: while text is held back the panel shows the step, the count and a ticking clock, then says why", () => {
    vi.useFakeTimers();
    try {
      const { trail } = run("what is wrong with ENG-1-07?", parseSse(RESTART).slice(0, 4));
      const mid = trail[trail.length - 1]!;
      render(<WorkingStatus items={mid.items} phase={mid.phase} />);
      expect(screen.getByRole("status")).toHaveTextContent("Listing your tickets · 1 step done");
      expect(screen.queryByText(/output check/)).toBeNull();
      act(() => vi.advanceTimersByTime(9000));
      expect(screen.getByText("9 s")).toBeInTheDocument();
      expect(screen.getByText(/The reply appears once Modisa's output check passes/)).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});
