import { readSse, parseSse } from "./sse";
import type {
  ActionOutcome,
  ChatRequest,
  HttpErrorBody,
  LabView,
  Me,
  Refusal,
  ResumeRequest,
  StreamEvent,
  TicketDetail,
  TicketView,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly body: HttpErrorBody;
  constructor(status: number, body: HttpErrorBody) {
    super(`API error ${status}: ${body.error}`);
    this.status = status;
    this.body = body;
  }
}

export interface ApiClientOptions {
  fetch: typeof fetch;
  baseUrl: string;
  getAccessToken: () => Promise<string | null>;
  /** Called once per 401 before the error is thrown: live mode signs out. */
  onUnauthorized?: () => void;
}

export function createApiClient(options: ApiClientOptions) {
  async function send(path: string, init: { method?: string; body?: unknown; signal?: AbortSignal } = {}) {
    const headers = new Headers();
    const token = await options.getAccessToken();
    if (token) headers.set("authorization", `Bearer ${token}`);
    if (init.body !== undefined) headers.set("content-type", "application/json");
    const res = await options.fetch(options.baseUrl + path, {
      method: init.method ?? "GET",
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      signal: init.signal,
    });
    if (!res.ok) {
      if (res.status === 401) options.onUnauthorized?.();
      let body: HttpErrorBody = { error: "internal" };
      try {
        body = (await res.json()) as HttpErrorBody;
      } catch {
        // keep the generic body
      }
      throw new ApiError(res.status, body);
    }
    return res;
  }

  async function json<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T | Refusal> {
    const res = await send(path, init);
    return (await res.json()) as T | Refusal;
  }

  async function* stream(path: string, body: unknown, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
    const res = await send(path, { method: "POST", body, signal });
    if (res.body) yield* readSse(res.body);
    else yield* parseSse(await res.text());
  }

  const enc = encodeURIComponent;
  return {
    me: () => json<Me>("/api/me"),
    tickets: async (): Promise<TicketView[] | Refusal> => {
      const r = await json<{ tickets: TicketView[] }>("/api/tickets");
      return "refused" in r ? r : r.tickets;
    },
    ticket: (id: string) => json<TicketDetail>(`/api/tickets/${enc(id)}`),
    fleet: async (): Promise<LabView[] | Refusal> => {
      const r = await json<{ labs: LabView[] }>("/api/fleet");
      return "refused" in r ? r : r.labs;
    },
    lab: async (id: string): Promise<LabView | Refusal> => {
      const r = await json<{ labs: LabView[] }>(`/api/fleet/${enc(id)}`);
      if ("refused" in r) return r;
      const lab = r.labs[0];
      return lab ?? { lab_id: id, machines: [] };
    },
    approve: (id: string) => json<ActionOutcome>(`/api/actions/${enc(id)}/approve`, { method: "POST" }),
    decline: (id: string) => json<ActionOutcome>(`/api/actions/${enc(id)}/decline`, { method: "POST" }),
    chat: (req: ChatRequest, signal?: AbortSignal) => stream("/api/chat", req, signal),
    resume: (req: ResumeRequest, signal?: AbortSignal) => stream("/api/chat/resume", req, signal),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;
