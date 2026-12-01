// The conversation panel's state, as a pure reducer over stream events and UI actions.
// Rule chips come only from refusal events; nothing here reads rule ids out of text.

import type {
  ActionOutcome,
  DecisionEvent,
  PendingActionEvent,
  RefusalEvent,
  RuleId,
  StreamEvent,
} from "../api/types";

export type Phase = "idle" | "sending" | "streaming" | "awaiting_approval" | "resuming" | "expired" | "error";

export type LocalStatus =
  | "pending"
  | "approving"
  | "declining"
  | "approved"
  | "declined"
  | "expired"
  | "refused"
  | "cancelled";

/** Shown on a proposal the guardrail cancelled; its controls stay disabled. */
export const CANCELLED_REASON = "Cancelled: a guardrail blocked the reply after this restart was proposed.";

export type ErrorInfo =
  | { kind: "model_unavailable" }
  | { kind: "stream"; message: string }
  | { kind: "unauthorized" }
  | { kind: "too_large" }
  | { kind: "rate_limited"; retryAfter: number }
  | { kind: "internal"; message?: string; retryable?: boolean };

export interface PendingItem {
  kind: "pending";
  id: number;
  action: PendingActionEvent;
  local: LocalStatus;
  outcome?: ActionOutcome;
  refusal?: { rule: RuleId; message: string };
  cancelReason?: string;
}

export type Item =
  | { kind: "user"; id: number; text: string }
  | { kind: "agent"; id: number; text: string }
  | { kind: "tool"; id: number; name: string; status: "started" | "finished"; refused: boolean }
  | { kind: "refusal"; id: number; refusal: RefusalEvent }
  | PendingItem
  | { kind: "decision"; id: number; decision: DecisionEvent }
  | { kind: "error"; id: number; error: ErrorInfo };

export interface ConversationState {
  phase: Phase;
  sessionId?: string;
  items: Item[];
  lastMessage?: { message: string; ticketId?: string };
  nextId: number;
}

export type ConversationAction =
  | { type: "send"; message: string; ticketId?: string }
  | { type: "retry" }
  | { type: "event"; event: StreamEvent }
  | { type: "stream_end" }
  | { type: "stopped" }
  | { type: "http_error"; error: ErrorInfo }
  | { type: "decision_start"; actionId: string; kind: "approve" | "decline" }
  | { type: "decision_outcome"; actionId: string; outcome: ActionOutcome }
  | { type: "decision_refused"; actionId: string; rule: RuleId; message: string }
  | { type: "decision_failed"; actionId: string }
  | { type: "action_expired"; actionId: string }
  | { type: "resume_start" };

export const initialConversation: ConversationState = { phase: "idle", items: [], nextId: 1 };

const BUSY: Phase[] = ["sending", "streaming", "resuming"];
export const isBusy = (phase: Phase) => BUSY.includes(phase);

type NewItem = Item extends infer T ? (T extends { id: number } ? Omit<T, "id"> : never) : never;

function push(state: ConversationState, item: NewItem): ConversationState {
  return { ...state, items: [...state.items, { ...item, id: state.nextId } as Item], nextId: state.nextId + 1 };
}

function patchPending(state: ConversationState, actionId: string, patch: Partial<PendingItem>): ConversationState {
  return {
    ...state,
    items: state.items.map((i) => (i.kind === "pending" && i.action.action_id === actionId ? { ...i, ...patch } : i)),
  };
}

/** Mark the live proposals made since the last message the technician sent as cancelled. */
function cancelThisRun(state: ConversationState): ConversationState {
  let lastUser = -1;
  state.items.forEach((i) => {
    if (i.kind === "user") lastUser = i.id;
  });
  return {
    ...state,
    items: state.items.map((i) =>
      i.kind === "pending" && i.id > lastUser && i.local === "pending"
        ? { ...i, local: "cancelled" as const, cancelReason: CANCELLED_REASON }
        : i,
    ),
  };
}

/** A run that ended leaves no step looking in progress: the server never sends "finished" for
 *  confirm_with_technician, which hands over to the Approve card instead. */
function settleTools(state: ConversationState): ConversationState {
  if (!state.items.some((i) => i.kind === "tool" && i.status === "started")) return state;
  return {
    ...state,
    items: state.items.map((i) => (i.kind === "tool" && i.status === "started" ? { ...i, status: "finished" as const } : i)),
  };
}

export const pendingCount = (state: ConversationState) =>
  state.items.filter((i) => i.kind === "pending" && i.local === "pending").length;

function applyEvent(state: ConversationState, event: StreamEvent): ConversationState {
  switch (event.type) {
    case "session":
      return { ...state, sessionId: event.data.session_id, phase: state.phase === "sending" ? "streaming" : state.phase };
    case "token": {
      const last = state.items[state.items.length - 1];
      const phase = state.phase === "sending" ? "streaming" : state.phase;
      if (last?.kind === "agent") {
        const items = state.items.slice(0, -1);
        items.push({ ...last, text: last.text + event.data.text });
        return { ...state, items, phase };
      }
      return push({ ...state, phase }, { kind: "agent", text: event.data.text });
    }
    case "tool": {
      if (event.data.status === "started") return push(state, { kind: "tool", name: event.data.name, status: "started", refused: false });
      const name = event.data.name;
      const refused = event.data.refused;
      let index = -1;
      state.items.forEach((i, n) => {
        if (i.kind === "tool" && i.name === name && i.status === "started") index = n;
      });
      if (index < 0) return push(state, { kind: "tool", name, status: "finished", refused });
      return {
        ...state,
        items: state.items.map((i, n) => (n === index && i.kind === "tool" ? { ...i, status: "finished", refused } : i)),
      };
    }
    case "refusal": {
      // A guardrail block after a proposal in the same run cancels that proposal server side.
      const next = event.data.source === "guardrail" ? cancelThisRun(state) : state;
      return push(next, { kind: "refusal", refusal: event.data });
    }
    case "pending_action": {
      const cancelled = event.data.status === "CANCELLED";
      // One live restart per machine: a repeat request returns the same action, so it updates
      // the existing control instead of adding a second one.
      if (state.items.some((i) => i.kind === "pending" && i.action.action_id === event.data.action_id)) {
        return cancelled ? patchPending(state, event.data.action_id, { local: "cancelled", cancelReason: CANCELLED_REASON }) : state;
      }
      return push(state, {
        kind: "pending",
        action: event.data,
        local: cancelled ? "cancelled" : "pending",
        ...(cancelled ? { cancelReason: CANCELLED_REASON } : {}),
      });
    }
    case "decision":
      return push(state, { kind: "decision", decision: event.data });
    case "done": {
      const waiting = event.data.awaiting_approval && pendingCount(state) > 0;
      return { ...settleTools(state), sessionId: event.data.session_id, phase: waiting ? "awaiting_approval" : "idle" };
    }
    case "error": {
      const error: ErrorInfo =
        event.data.code === "model_unavailable" ? { kind: "model_unavailable" } : { kind: "stream", message: event.data.message };
      return push({ ...settleTools(state), phase: "error" }, { kind: "error", error });
    }
  }
}

export function reduce(state: ConversationState, action: ConversationAction): ConversationState {
  switch (action.type) {
    case "send": {
      const next = push(state, { kind: "user", text: action.message });
      return { ...next, phase: "sending", lastMessage: { message: action.message, ticketId: action.ticketId } };
    }
    case "retry": {
      const items = [...state.items];
      while (items[items.length - 1]?.kind === "error") items.pop();
      return { ...state, items, phase: "sending" };
    }
    case "event":
      return applyEvent(state, action.event);
    case "stream_end":
      return isBusy(state.phase) ? { ...settleTools(state), phase: "idle" } : settleTools(state);
    case "stopped":
      return { ...settleTools(state), phase: "idle" };
    case "http_error":
      return push({ ...settleTools(state), phase: "error" }, { kind: "error", error: action.error });
    case "decision_start":
      return patchPending(state, action.actionId, { local: action.kind === "approve" ? "approving" : "declining" });
    case "decision_outcome": {
      const next = patchPending(state, action.actionId, {
        local: action.outcome.status === "APPROVED" ? "approved" : "declined",
        outcome: action.outcome,
      });
      return { ...next, phase: "resuming" };
    }
    case "decision_refused": {
      const next = patchPending(state, action.actionId, {
        local: "refused",
        refusal: { rule: action.rule, message: action.message },
      });
      return { ...next, phase: pendingCount(next) > 0 ? "awaiting_approval" : "idle" };
    }
    case "decision_failed": {
      const next = patchPending(state, action.actionId, { local: "pending" });
      return push(
        { ...next, phase: "awaiting_approval" },
        { kind: "error", error: { kind: "internal", message: "That decision was not recorded. Press the button again.", retryable: false } },
      );
    }
    case "action_expired": {
      const next = patchPending(state, action.actionId, { local: "expired" });
      return state.phase === "awaiting_approval" && pendingCount(next) === 0 ? { ...next, phase: "expired" } : next;
    }
    case "resume_start":
      return { ...state, phase: "resuming" };
  }
}
