import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../api/client";
import { isRefusal, type ChatRequest, type StreamEvent } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import {
  initialConversation,
  isBusy,
  pendingCount,
  reduce,
  type ConversationAction,
  type ConversationState,
  type ErrorInfo,
} from "./conversation";

export interface ActiveTicket {
  id: string;
  machineId: string | null;
}

export interface ConversationValue {
  activeTicket: ActiveTicket | null;
  setActiveTicket: (ticket: ActiveTicket | null) => void;
  thread: ConversationState;
  busy: boolean;
  /** Restart cards awaiting a decision, across every thread. */
  awaitingCount: number;
  /** `withoutTicket` keeps the open ticket's thread (and its restart cards) but sends no ticket id. */
  send: (message: string, options?: { ticketId?: string | null; machineId?: string | null; withoutTicket?: boolean }) => Promise<void>;
  retry: () => Promise<void>;
  approve: (actionId: string) => Promise<void>;
  decline: (actionId: string) => Promise<void>;
  expire: (actionId: string) => void;
  stop: () => void;
  reset: () => void;
  /** Machine ids whose approve request is in flight. */
  restarting: ReadonlySet<string>;
  fleetVersion: number;
  panelOpen: boolean | null;
  setPanelOpen: (open: boolean | null) => void;
}

const Ctx = createContext<ConversationValue | null>(null);
const GENERAL = "general";

export function toErrorInfo(error: unknown): ErrorInfo {
  if (error instanceof ApiError) {
    const body = error.body;
    if (error.status === 401) return { kind: "unauthorized" };
    if (error.status === 413) return { kind: "too_large" };
    if (error.status === 429) return { kind: "rate_limited", retryAfter: body.error === "rate_limited" ? body.retry_after_s : 0 };
  }
  return { kind: "internal" };
}

export function ConversationProvider({ children }: { children: ReactNode }) {
  const { client } = useAuth();
  const [threads, setThreads] = useState<Record<string, ConversationState>>({});
  const threadsRef = useRef(threads);
  const [active, setActive] = useState<ActiveTicket | null>(null);
  const activeRef = useRef<ActiveTicket | null>(null);
  const aborts = useRef<Record<string, AbortController>>({});
  const [restarting, setRestarting] = useState<ReadonlySet<string>>(new Set());
  const [fleetVersion, setFleetVersion] = useState(0);
  const [panelOpen, setPanelOpen] = useState<boolean | null>(null);

  const dispatch = useCallback((key: string, action: ConversationAction) => {
    const next = { ...threadsRef.current, [key]: reduce(threadsRef.current[key] ?? initialConversation, action) };
    threadsRef.current = next;
    setThreads(next);
  }, []);

  const setActiveTicket = useCallback((ticket: ActiveTicket | null) => {
    activeRef.current = ticket;
    setActive(ticket);
  }, []);

  const runStream = useCallback(
    async (key: string, open: (signal: AbortSignal) => AsyncIterable<StreamEvent>) => {
      const controller = new AbortController();
      aborts.current[key] = controller;
      try {
        for await (const event of open(controller.signal)) dispatch(key, { type: "event", event });
      } catch (error) {
        if (controller.signal.aborted) dispatch(key, { type: "stopped" });
        else dispatch(key, { type: "http_error", error: toErrorInfo(error) });
      }
      dispatch(key, { type: "stream_end" });
    },
    [dispatch],
  );

  const stream = useCallback(
    (key: string, message: string, ticketId: string | undefined) =>
      runStream(key, (signal) => {
        const req: ChatRequest = { message };
        const session = threadsRef.current[key]?.sessionId;
        if (session) req.session_id = session;
        if (ticketId) req.ticket_id = ticketId;
        return client.chat(req, signal);
      }),
    [client, runStream],
  );

  const send = useCallback<ConversationValue["send"]>(
    async (message, options) => {
      if (options && options.ticketId !== undefined) {
        setActiveTicket(options.ticketId === null ? null : { id: options.ticketId, machineId: options.machineId ?? null });
      }
      const ticketId = options && options.ticketId !== undefined ? (options.ticketId ?? undefined) : activeRef.current?.id;
      const key = ticketId ?? GENERAL;
      const sentTicketId = options?.withoutTicket ? undefined : ticketId;
      if (isBusy((threadsRef.current[key] ?? initialConversation).phase)) return;
      dispatch(key, { type: "send", message, ticketId: sentTicketId });
      await stream(key, message, sentTicketId);
    },
    [dispatch, setActiveTicket, stream],
  );

  const retry = useCallback(async () => {
    const ticketId = activeRef.current?.id;
    const key = ticketId ?? GENERAL;
    const state = threadsRef.current[key];
    if (!state?.lastMessage || isBusy(state.phase)) return;
    dispatch(key, { type: "retry" });
    await stream(key, state.lastMessage.message, state.lastMessage.ticketId);
  }, [dispatch, stream]);

  const decide = useCallback(
    async (kind: "approve" | "decline", actionId: string) => {
      let key = "";
      let machineId = "";
      for (const [k, t] of Object.entries(threadsRef.current)) {
        const item = t.items.find((i) => i.kind === "pending" && i.action.action_id === actionId);
        if (item?.kind === "pending" && item.local === "pending") {
          key = k;
          machineId = item.action.machine_id;
        }
      }
      if (!key) return;
      dispatch(key, { type: "decision_start", actionId, kind });
      if (kind === "approve") setRestarting((s) => new Set(s).add(machineId));
      const release = () =>
        setRestarting((s) => {
          const next = new Set(s);
          next.delete(machineId);
          return next;
        });
      try {
        const res = kind === "approve" ? await client.approve(actionId) : await client.decline(actionId);
        if (isRefusal(res)) {
          dispatch(key, { type: "decision_refused", actionId, rule: res.rule, message: res.message });
          release();
          return;
        }
        dispatch(key, { type: "decision_outcome", actionId, outcome: res });
        release();
        setFleetVersion((v) => v + 1);
        const session = threadsRef.current[key]?.sessionId;
        if (session) await runStream(key, (signal) => client.resume({ session_id: session, action_id: actionId }, signal));
        else dispatch(key, { type: "stream_end" });
      } catch {
        release();
        dispatch(key, { type: "decision_failed", actionId });
      }
    },
    [client, dispatch, runStream],
  );

  const approve = useCallback((id: string) => decide("approve", id), [decide]);
  const decline = useCallback((id: string) => decide("decline", id), [decide]);

  const expire = useCallback(
    (actionId: string) => {
      for (const [k, t] of Object.entries(threadsRef.current)) {
        if (t.items.some((i) => i.kind === "pending" && i.action.action_id === actionId && i.local === "pending")) {
          dispatch(k, { type: "action_expired", actionId });
        }
      }
    },
    [dispatch],
  );

  const stop = useCallback(() => {
    aborts.current[activeRef.current?.id ?? GENERAL]?.abort();
  }, []);

  const reset = useCallback(() => {
    Object.values(aborts.current).forEach((c) => c.abort());
    threadsRef.current = {};
    setThreads({});
    setActiveTicket(null);
    setPanelOpen(null);
  }, [setActiveTicket]);

  // Unmounted when a session ends (see SessionConversation): stop every stream still running.
  useEffect(() => {
    const running = aborts.current;
    return () => Object.values(running).forEach((c) => c.abort());
  }, []);

  const thread = threads[active?.id ?? GENERAL] ?? initialConversation;
  const awaitingCount = Object.values(threads).reduce((n, t) => n + pendingCount(t), 0);

  const value = useMemo<ConversationValue>(
    () => ({
      activeTicket: active,
      setActiveTicket,
      thread,
      busy: isBusy(thread.phase),
      awaitingCount,
      send,
      retry,
      approve,
      decline,
      expire,
      stop,
      reset,
      restarting,
      fleetVersion,
      panelOpen,
      setPanelOpen,
    }),
    [active, setActiveTicket, thread, awaitingCount, send, retry, approve, decline, expire, stop, reset, restarting, fleetVersion, panelOpen],
  );
  return <Ctx value={value}>{children}</Ctx>;
}

/** One conversation per session: Sign out, a 401 or a failed token refresh changes the auth
 *  epoch, which drops every thread and restart card so the next technician starts clean. */
export function SessionConversation({ children }: { children: ReactNode }) {
  const { epoch } = useAuth();
  return <ConversationProvider key={epoch}>{children}</ConversationProvider>;
}

export function useConversation(): ConversationValue {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useConversation needs ConversationProvider");
  return ctx;
}
