import { useEffect, useRef, useState } from "react";
import type { PendingItem } from "../state/conversation";
import { RefusalRow } from "./RefusalRow";

interface Props {
  item: PendingItem;
  onApprove: (actionId: string) => void;
  onDecline: (actionId: string) => void;
  onExpire?: (actionId: string) => void;
  now?: () => number;
}

const clock = (seconds: number) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

export function ApproveControl({ item, onApprove, onDecline, onExpire, now = Date.now }: Props) {
  const { action, local, outcome } = item;
  const expiresAt = Date.parse(action.expires_at);
  const [current, setCurrent] = useState(() => now());
  const [announcement, setAnnouncement] = useState("");
  const used = useRef(false);
  const nowRef = useRef(now);
  useEffect(() => {
    nowRef.current = now;
  });

  useEffect(() => {
    if (local === "pending") used.current = false;
  }, [local]);

  const expired = current >= expiresAt;
  const live = local === "pending" || local === "approving" || local === "declining";

  useEffect(() => {
    if (!live) return;
    const tick = () => {
      const t = nowRef.current();
      setCurrent(t);
      const left = Math.ceil((expiresAt - t) / 1000);
      if (left > 0 && (left % 60 === 0 || left === 30)) setAnnouncement(`Restart request expires in ${clock(left)}`);
    };
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [live, expiresAt]);

  useEffect(() => {
    if (expired && local === "pending") onExpire?.(action.action_id);
  }, [expired, local, onExpire, action.action_id]);

  const remaining = Math.max(0, Math.ceil((expiresAt - current) / 1000));
  const busy = local === "approving" || local === "declining";
  const cancelled = local === "cancelled";
  const showButtons = local === "pending" || busy || cancelled || (local === "expired" && !outcome);
  const showExpired = (expired && local === "pending") || local === "expired";

  const press = (fn: (id: string) => void) => () => {
    if (used.current || expired || cancelled) return;
    used.current = true;
    fn(action.action_id);
  };

  return (
    <div
      role="group"
      aria-label={`Restart ${action.machine_id} for ${action.ticket_id}`}
      className="rounded-card border border-border bg-surface p-3"
    >
      <h3 className="text-lead font-semibold text-ink">
        Restart <span className="font-mono">{action.machine_id}</span>
      </h3>
      <dl className="mt-2 grid grid-cols-[4.5rem_1fr] gap-y-1 text-body">
        <dt className="text-muted">Machine</dt>
        <dd className="font-mono text-meta leading-5">{action.machine_id}</dd>
        <dt className="text-muted">Ticket</dt>
        <dd className="font-mono text-meta leading-5">{action.ticket_id}</dd>
        {(live || showExpired) && !cancelled ? (
          <>
            <dt className="text-muted">Expires</dt>
            <dd>{expired ? "expired" : `in ${clock(remaining)}`}</dd>
          </>
        ) : null}
      </dl>
      <span className="sr-only" aria-live="polite">
        {announcement}
      </span>

      {local === "approved" && outcome ? (
        <div className="mt-3 border-t border-rule pt-2">
          <p className="text-body font-medium text-ink">Approved</p>
          <p className="text-body text-ink">
            <span className="font-mono text-meta">{outcome.machine_id}</span> now reads {outcome.machine_state}
          </p>
          <p className="break-all font-mono text-meta text-muted">Audit {outcome.audit_id}</p>
        </div>
      ) : null}
      {local === "declined" ? <p className="mt-3 border-t border-rule pt-2 text-body text-ink">Declined. Nothing changed.</p> : null}
      {local === "refused" && item.refusal ? (
        <div className="mt-3 border-t border-rule pt-2">
          <RefusalRow rule={item.refusal.rule} message={item.refusal.message} source="approve" />
        </div>
      ) : null}

      {showButtons ? (
        <>
          <p className="mt-3 text-meta text-muted">
            Nothing happens until you press Approve. Typing yes in the chat does not approve.
          </p>
          {showExpired && !cancelled ? <p className="mt-2 text-body text-ink">Expired. Ask Modisa again for a new restart request.</p> : null}
          {cancelled ? <p className="mt-2 text-body text-ink">{item.cancelReason}</p> : null}
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              disabled={busy || expired || cancelled}
              onClick={press(onApprove)}
              className="h-9 rounded-control bg-primary px-4 text-body font-medium text-white disabled:opacity-50"
            >
              {local === "approving" ? "Approving…" : "Approve"}
            </button>
            <button
              type="button"
              disabled={busy || expired || cancelled}
              onClick={press(onDecline)}
              className="h-9 rounded-control bg-raised px-4 text-body font-medium text-ink disabled:opacity-50"
            >
              {local === "declining" ? "Declining…" : "Decline"}
            </button>
          </div>
        </>
      ) : null}
    </div>
  );
}
