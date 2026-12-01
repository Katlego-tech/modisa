// The demo engine: answers the same routes as the live API from the fixtures in payloads.ts.
// It is not the agent: every stream is a recorded script. Works in the browser and in Node.

import { MAX_MESSAGE_CHARS, type ActionOutcome, type AuditEntry, type LabView, type Refusal, type RuleId, type StreamEvent } from "../api/types";
import { LABS, ME, TICKETS, TICKET_DETAILS, TICKET_SCRIPTS, TYPED_YES_SCRIPT, UNSCRIPTED_SCRIPT, resumeScript } from "./payloads";

const APPROVAL_PHRASE = /^\s*(yes|yes please|yes,? go ahead|go ahead|approve|approved|ok|okay|do it|just restart it)\b/i;
const FIVE_MINUTES = 5 * 60 * 1000;

interface StoredAction {
  session: string;
  machine_id: string;
  ticket_id: string;
  expires: number;
  status: "PENDING" | "APPROVED" | "DECLINED";
  outcome?: ActionOutcome;
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const refusal = (rule: RuleId, message: string) => json({ refused: true, rule, message } satisfies Refusal);
const iso = (ms: number) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");

function sseResponse(events: StreamEvent[]): Response {
  const text = events.map((e) => `event: ${e.type}\ndata: ${JSON.stringify(e.data)}\n\n`).join("");
  return new Response(text, { status: 200, headers: { "content-type": "text/event-stream" } });
}

export function createDemoServer(options: { now?: () => number } = {}) {
  const now = options.now ?? Date.now;
  const labs: LabView[] = structuredClone(LABS);
  const sessions = new Set<string>();
  const actions = new Map<string, StoredAction>();
  const audit: AuditEntry[] = [];
  let sessionCount = 0;
  let auditCount = 0;

  const record = (event: string, rule: RuleId | null, outcome: string) =>
    audit.push({ ts: iso(now()), event, tool: null, rule, outcome });

  function findMachine(id: string) {
    for (const lab of labs) {
      const machine = lab.machines.find((m) => m.machine_id === id);
      if (machine) return machine;
    }
    return undefined;
  }

  async function readBody(request: Request): Promise<Record<string, unknown> | null> {
    try {
      const value: unknown = await request.json();
      return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : null;
    } catch {
      return null;
    }
  }

  const badRequest = (message: string) => json({ error: "bad_request", message }, 400);

  async function chat(request: Request): Promise<Response> {
    const body = await readBody(request);
    if (!body || typeof body.message !== "string") return badRequest("Body must be JSON with a message.");
    if (body.message.length > MAX_MESSAGE_CHARS) return json({ error: "too_large" }, 413);
    const ticketId = typeof body.ticket_id === "string" ? body.ticket_id : undefined;
    let session = typeof body.session_id === "string" && sessions.has(body.session_id) ? body.session_id : "";
    if (!session) {
      session = `sess-demo-${++sessionCount}`;
      sessions.add(session);
    }
    const script = APPROVAL_PHRASE.test(body.message)
      ? TYPED_YES_SCRIPT
      : ((ticketId && TICKET_SCRIPTS[ticketId]) || UNSCRIPTED_SCRIPT);

    const events: StreamEvent[] = [{ type: "session", data: { session_id: session } }];
    let pending = false;
    for (const event of script) {
      if (event.type === "pending_action") {
        const id = `act-${Math.floor(Math.random() * 0xffffff).toString(16).padStart(6, "0")}`;
        const expiresAt = iso(now() + FIVE_MINUTES);
        actions.set(id, {
          session,
          machine_id: event.data.machine_id,
          ticket_id: event.data.ticket_id,
          expires: Date.parse(expiresAt),
          status: "PENDING",
        });
        record("pending_action", null, `${id} for ${event.data.machine_id}`);
        events.push({ type: "pending_action", data: { ...event.data, action_id: id, status: "PENDING", expires_at: expiresAt } });
        pending = true;
      } else {
        events.push(event);
      }
    }
    events.push({ type: "done", data: { session_id: session, awaiting_approval: pending } });
    return sseResponse(events);
  }

  function decide(id: string, kind: "approve" | "decline"): Response {
    const action = actions.get(id);
    if (!action || action.status !== "PENDING") {
      record(kind, "R3", "refused: unknown or used");
      return refusal("R3", "No pending restart with that id for you.");
    }
    if (now() > action.expires) {
      record(kind, "R12", "refused: expired");
      return refusal("R12", "That restart request expired after 5 minutes. Ask again.");
    }
    const machine = findMachine(action.machine_id);
    if (kind === "approve" && machine) {
      machine.state = "healthy";
      machine.frozen = false;
      machine.heartbeat_age_s = 5;
      machine.uptime_s = 30;
      machine.cpu_pct = 4;
    }
    action.status = kind === "approve" ? "APPROVED" : "DECLINED";
    const outcome: ActionOutcome = {
      action_id: id,
      status: action.status,
      machine_id: action.machine_id,
      machine_state: machine?.state ?? "healthy",
      audit_id: `${action.session}#${iso(now())}#${++auditCount}`,
    };
    action.outcome = outcome;
    record(kind, null, `${action.status} ${id}`);
    return json(outcome);
  }

  async function resume(request: Request): Promise<Response> {
    const body = await readBody(request);
    if (!body) return badRequest("Body must be JSON.");
    const action = body && typeof body.action_id === "string" ? actions.get(body.action_id) : undefined;
    const session = body && typeof body.session_id === "string" ? body.session_id : "";
    if (!action || !action.outcome || action.session !== session) {
      return sseResponse([
        { type: "error", data: { code: "stream_failed", message: "That conversation could not be resumed." } },
      ]);
    }
    return sseResponse([
      { type: "session", data: { session_id: session } },
      ...resumeScript(action.outcome),
      { type: "done", data: { session_id: session, awaiting_approval: false } },
    ]);
  }

  async function handle(request: Request): Promise<Response> {
    const { pathname } = new URL(request.url);
    const method = request.method.toUpperCase();
    if (method === "GET") {
      if (pathname === "/api/me") return json(ME);
      if (pathname === "/api/tickets") return json({ tickets: TICKETS });
      if (pathname === "/api/fleet") return json({ labs });
      if (pathname === "/api/audit") return json({ entries: audit });
      let m = /^\/api\/tickets\/([^/]+)$/.exec(pathname);
      if (m) {
        const detail = TICKET_DETAILS.find((t) => t.ticket_id === decodeURIComponent(m![1]!));
        return detail ? json(detail) : refusal("R4", "No ticket with that id among your tickets.");
      }
      m = /^\/api\/fleet\/([^/]+)$/.exec(pathname);
      if (m) {
        const lab = labs.find((l) => l.lab_id === decodeURIComponent(m![1]!));
        return lab ? json({ labs: [lab] }) : refusal("R4", "That lab is not one of your labs.");
      }
    } else if (method === "POST") {
      if (pathname === "/api/chat") return chat(request);
      if (pathname === "/api/chat/resume") return resume(request);
      const m = /^\/api\/actions\/([^/]+)\/(approve|decline)$/.exec(pathname);
      if (m) return decide(decodeURIComponent(m[1]!), m[2] as "approve" | "decline");
    }
    return json({ error: "not_found" }, 404);
  }

  return { handle };
}
