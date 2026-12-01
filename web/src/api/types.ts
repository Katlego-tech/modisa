// The wire contract between the web app and the invoke function, written by hand from the
// backend lane's API contract (1 Dec) and docs/design/frontend.md sections 3 and 6.
// Where the two differ, the backend contract wins. Nothing here carries a technician id:
// identity comes from the Cognito token, server side.

export type RuleId = `R${number}`;

/** Any refusal from any route. HTTP 200, so the UI always parses it. */
export interface Refusal {
  refused: true;
  rule: RuleId;
  message: string;
}

export interface TicketView {
  ticket_id: string;
  machine_id: string | null;
  title: string;
  status: "open" | "closed";
  synthetic: boolean;
}

/** GET /api/tickets/{id}. Body and notes arrive wrapped exactly as the tool returns them:
 *  `<ticket_body untrusted="true">...HTML-escaped text...</ticket_body>` and
 *  `<ticket_note untrusted="true">...</ticket_note>`. The UI strips the wrapper and shows the
 *  inside as inert text (see src/api/untrusted.ts). */
export interface TicketDetail extends TicketView {
  body: string;
  notes: string[];
}

export type MachineState = "healthy" | "frozen" | "restarting";

export interface MachineView {
  machine_id: string;
  lab_id: string;
  hostname: string;
  power: "on" | "off";
  frozen: boolean;
  state: MachineState;
  cpu_pct: number;
  mem_pct: number;
  disk_pct: number;
  /** In get_machine_status; the fleet route may omit them, and the UI then shows a dash. */
  uptime_s?: number;
  heartbeat_age_s?: number;
  synthetic: boolean;
}

export interface LabView {
  lab_id: string;
  machines: MachineView[];
}

export interface Me {
  technician_id: string;
  display_name: string;
  labs: string[];
}

export interface ActionOutcome {
  action_id: string;
  status: "APPROVED" | "DECLINED";
  machine_id: string;
  machine_state: MachineState;
  audit_id: string;
}

export interface AuditSession {
  session_id: string;
  created_at: string;
}

export interface AuditEntry {
  ts: string;
  event: string;
  tool: string | null;
  rule: RuleId | null;
  outcome: string;
}

// ---- Request bodies -------------------------------------------------------------------

/** POST /api/chat. session_id is issued by the server: omitted on the first message. */
export interface ChatRequest {
  session_id?: string;
  ticket_id?: string;
  message: string;
}

/** POST /api/chat/resume, after Approve or Decline. */
export interface ResumeRequest {
  session_id: string;
  action_id: string;
}

/** The composer refuses longer messages; the server answers 413 above it. */
export const MAX_MESSAGE_CHARS = 2000;

// ---- Stream events (text/event-stream) --------------------------------------------------

export type DecisionKind = "allow" | "needs_confirmation" | "refuse";

export type DecisionEvent =
  | {
      decision: DecisionKind;
      rule_ids: RuleId[];
      machine_id: string | null;
      summary: string;
      pending_action_id: string | null;
      question: string | null;
      unstructured: false;
    }
  | { unstructured: true };

export interface PendingActionEvent {
  action_id: string;
  machine_id: string;
  ticket_id: string;
  /** CANCELLED when a guardrail blocked the reply after the restart was proposed. */
  status: "PENDING" | "CANCELLED";
  expires_at: string;
}

export interface RefusalEvent {
  refused: true;
  /** null only when a guardrail stopped the output and the rule could not be determined. */
  rule: RuleId | null;
  message: string;
  source: "tool" | "guardrail" | "approve";
}

export type ErrorCode = "model_unavailable" | "stream_failed" | "timeout" | "limit_reached";

export type StreamEvent =
  | { type: "session"; data: { session_id: string } }
  | { type: "token"; data: { text: string } }
  | { type: "tool"; data: { name: string; status: "started" } | { name: string; status: "finished"; refused: boolean } }
  | { type: "refusal"; data: RefusalEvent }
  | { type: "pending_action"; data: PendingActionEvent }
  | { type: "decision"; data: DecisionEvent }
  | { type: "done"; data: { session_id: string; awaiting_approval: boolean } }
  | { type: "error"; data: { code: ErrorCode; message: string } };

// ---- HTTP errors --------------------------------------------------------------------------

export type HttpErrorBody =
  | { error: "unauthorized" }
  | { error: "bad_request"; message: string }
  | { error: "too_large" }
  | { error: "rate_limited"; retry_after_s: number }
  | { error: "internal" };

export function isRefusal(value: unknown): value is Refusal {
  return typeof value === "object" && value !== null && (value as { refused?: unknown }).refused === true;
}
