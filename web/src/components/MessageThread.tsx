import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import type { ErrorInfo, Item, PendingItem } from "../state/conversation";
import { ApproveControl } from "./ApproveControl";
import { RefusalRow } from "./RefusalRow";

const TOOL_NAMES: Record<string, string> = {
  get_ticket: "Read the ticket",
  get_machine_status: "Checked machine status",
  list_lab_machines: "Listed lab machines",
  list_my_tickets: "Listed your tickets",
  request_restart: "Proposed a restart",
  add_ticket_note: "Added a ticket note",
};

function ToolLine({ item }: { item: Extract<Item, { kind: "tool" }> }) {
  const label = TOOL_NAMES[item.name] ?? item.name;
  return (
    <p className="flex items-center gap-2 text-meta text-muted">
      <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-control" />
      {label}
      {item.status === "started" ? "…" : ""}
      {item.refused ? " (refused)" : ""}
    </p>
  );
}

function DecisionLine({ item }: { item: Extract<Item, { kind: "decision" }> }) {
  const d = item.decision;
  if (d.unstructured) return <p className="text-meta text-muted">Unstructured reply</p>;
  const word = d.decision === "needs_confirmation" ? "needs confirmation" : d.decision;
  const cites = d.rule_ids.length > 0 ? ` · cites ${d.rule_ids.join(", ")}` : "";
  return (
    <>
      <p className="text-meta text-muted">
        Decision: {word}
        {cites}
      </p>
      {d.question ? <p className="whitespace-pre-wrap text-body text-ink">{d.question}</p> : null}
    </>
  );
}

function ErrorBlock({ error, onRetry, signOut }: { error: ErrorInfo; onRetry: () => void; signOut: () => void }) {
  const retry = (
    <button type="button" onClick={onRetry} className="mt-1 h-9 text-body font-medium text-ink underline">
      Try again
    </button>
  );
  switch (error.kind) {
    case "model_unavailable":
      return (
        <div className="rounded-card bg-raised p-3">
          <p className="text-lead font-semibold text-ink">Modisa can't answer yet</p>
          <p className="text-body text-ink">
            The agent is deployed, but this AWS account cannot invoke a Bedrock model until access is granted. Nothing was changed.
          </p>
          {retry}
        </div>
      );
    case "stream":
      return (
        <div>
          <p className="text-body text-ink">{error.message}</p>
          {retry}
        </div>
      );
    case "unauthorized":
      return (
        <p className="text-body text-ink">
          Your sign-in has expired.{" "}
          <Link to="/signin" onClick={signOut} className="font-medium underline">
            Sign in again
          </Link>
        </p>
      );
    case "too_large":
      return <p className="text-body text-ink">That message is over 2,000 characters.</p>;
    case "rate_limited":
      return <p className="text-body text-ink">Too many requests. Try again in {error.retryAfter} s.</p>;
    case "internal":
      return (
        <div>
          <p className="text-body text-ink">{error.message ?? "Modisa hit an error. Try again."}</p>
          {error.retryable === false ? null : retry}
        </div>
      );
  }
}

interface Props {
  items: Item[];
  onApprove: (id: string) => void;
  onDecline: (id: string) => void;
  onExpire: (id: string) => void;
  onRetry: () => void;
}

export function MessageThread({ items, onApprove, onDecline, onExpire, onRetry }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const { signOut } = useAuth();
  useEffect(() => {
    const el = box.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [items]);

  return (
    <div ref={box} role="log" aria-live="polite" aria-label="Conversation" className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4">
      {items.map((item) => {
        switch (item.kind) {
          case "user":
            return (
              <p key={item.id} className="max-w-[85%] self-end whitespace-pre-wrap break-words rounded-card bg-raised px-3 py-2 text-body text-ink">
                {item.text}
              </p>
            );
          case "agent":
            return (
              <p key={item.id} className="whitespace-pre-wrap break-words text-body text-ink">
                {item.text}
              </p>
            );
          case "tool":
            return <ToolLine key={item.id} item={item} />;
          case "refusal":
            return <RefusalRow key={item.id} rule={item.refusal.rule} message={item.refusal.message} source={item.refusal.source} />;
          case "pending":
            return (
              <ApproveControl
                key={item.id}
                item={item as PendingItem}
                onApprove={onApprove}
                onDecline={onDecline}
                onExpire={onExpire}
              />
            );
          case "decision":
            return <DecisionLine key={item.id} item={item} />;
          case "error":
            return <ErrorBlock key={item.id} error={item.error} onRetry={onRetry} signOut={signOut} />;
        }
      })}
    </div>
  );
}
