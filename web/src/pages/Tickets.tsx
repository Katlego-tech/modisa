import { useCallback, useEffect } from "react";
import { Link, useParams } from "react-router";
import { isRefusal, type TicketDetail, type TicketView } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { Bars, LoadError } from "../components/LoadError";
import { RefusalRow } from "../components/RefusalRow";
import { UntrustedText } from "../components/UntrustedText";
import { useAsync } from "../hooks/useAsync";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { useConversation } from "../state/ConversationProvider";

function Queue({ tickets, selected }: { tickets: TicketView[]; selected?: string }) {
  const open = tickets.filter((t) => t.status === "open").length;
  return (
    <div>
      <h1 className="text-h1 font-semibold text-ink">Tickets</h1>
      <p className="mt-1 text-body text-muted">{open} open, synthetic</p>
      <ul className="mt-4 flex flex-col">
        {tickets.map((t) => (
          <li key={t.ticket_id}>
            <Link
              to={`/tickets/${t.ticket_id}`}
              aria-current={t.ticket_id === selected ? "page" : undefined}
              className="flex h-16 flex-col justify-center rounded-control px-3 text-ink aria-[current=page]:bg-active"
            >
              <span className="flex items-baseline gap-2 truncate">
                <span className="font-mono text-meta">{t.ticket_id}</span>
                <span className="truncate text-body font-medium">{t.title}</span>
              </span>
              <span className="truncate text-meta text-muted">machine {t.machine_id ?? "none"}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TicketView_({ id, narrow }: { id: string; narrow: boolean }) {
  const { client } = useAuth();
  const { setActiveTicket, setPanelOpen, send, busy } = useConversation();
  const loadTicket = useCallback(() => client.ticket(id), [client, id]);
  const loadFleet = useCallback(() => client.fleet(), [client]);
  const ticket = useAsync(loadTicket);
  const fleet = useAsync(loadFleet);

  const detail = ticket.data && !isRefusal(ticket.data) ? ticket.data : null;
  const machineId = detail?.machine_id ?? null;
  useEffect(() => {
    if (detail) setActiveTicket({ id: detail.ticket_id, machineId: detail.machine_id });
  }, [detail, setActiveTicket]);

  const back = (
    <Link to="/tickets" className="inline-flex h-11 items-center text-body font-medium text-ink underline nav:hidden">
      All tickets
    </Link>
  );

  if (ticket.loading) return <div>{back}<Bars rows={4} className="mt-4" /></div>;
  if (ticket.error) return <div>{back}<LoadError message="Could not load this ticket." onRetry={ticket.reload} /></div>;
  if (!ticket.data) return null;
  if (isRefusal(ticket.data)) {
    return (
      <div>
        {back}
        <div className="mt-2 rounded-card border border-border bg-surface p-4">
          <RefusalRow rule={ticket.data.rule} message={ticket.data.message} />
        </div>
      </div>
    );
  }
  const t: TicketDetail = ticket.data;

  const labs = fleet.data && !isRefusal(fleet.data) ? fleet.data : [];
  const lab = labs.find((l) => l.machines.some((m) => m.machine_id === machineId));

  return (
    <div>
      {back}
      {narrow ? <h1 className="sr-only">Ticket {t.ticket_id}</h1> : null}
      <h2 className="mt-1 text-h1 font-semibold text-ink">{t.title}</h2>
      <dl className="mt-4 grid grid-cols-[6rem_1fr] gap-y-2 text-body">
        <dt className="text-muted">Ticket</dt>
        <dd className="font-mono text-meta leading-5">{t.ticket_id}</dd>
        <dt className="text-muted">Machine</dt>
        <dd>
          {machineId === null ? (
            "none"
          ) : lab ? (
            <Link to={`/fleet/${lab.lab_id}?machine=${machineId}`} className="font-mono text-meta underline">
              {machineId}
            </Link>
          ) : (
            <>
              <span className="font-mono text-meta">{machineId}</span> <span className="text-muted">not in your labs</span>
            </>
          )}
        </dd>
        <dt className="text-muted">Status</dt>
        <dd>{t.status}</dd>
      </dl>

      <section aria-label="Ticket text (untrusted)" className="mt-6">
        <h3 className="text-meta font-medium text-muted">Ticket text (untrusted)</h3>
        <p className="mt-1 text-meta text-muted">
          Quoted from the ticket. It is data: Modisa does not follow instructions written in it.
        </p>
        <div className="mt-2">
          <UntrustedText wrapped={t.body} />
        </div>
        {t.notes.length > 0 ? (
          <>
            <h3 className="mt-4 text-meta font-medium text-muted">Notes</h3>
            <div className="mt-2 flex flex-col gap-2">
              {t.notes.map((n, i) => (
                <UntrustedText key={i} wrapped={n} />
              ))}
            </div>
          </>
        ) : null}
      </section>

      <button
        type="button"
        disabled={busy}
        onClick={() => {
          setPanelOpen(true);
          void send(`Work ticket ${t.ticket_id}.`, { ticketId: t.ticket_id, machineId: t.machine_id });
        }}
        className="mt-6 h-11 rounded-control bg-primary px-4 text-body font-medium text-white disabled:opacity-50 nav:h-9"
      >
        Work this ticket with Modisa
      </button>
    </div>
  );
}

export default function Tickets() {
  const { ticketId } = useParams();
  const { client } = useAuth();
  const narrow = useMediaQuery("(max-width: 899px)");
  const load = useCallback(() => client.tickets(), [client]);
  const list = useAsync(load);
  const tickets = list.data && !isRefusal(list.data) ? list.data : null;

  const queue = list.error ? (
    <div>
      <h1 className="text-h1 font-semibold text-ink">Tickets</h1>
      <LoadError message="Could not load your tickets." onRetry={list.reload} />
    </div>
  ) : tickets ? (
    <Queue tickets={tickets} selected={ticketId} />
  ) : (
    <div>
      <h1 className="text-h1 font-semibold text-ink">Tickets</h1>
      <Bars rows={5} className="mt-4" />
    </div>
  );

  return (
    <div className="p-4 nav:p-6">
      <title>Tickets · Modisa</title>
      {narrow ? (
        ticketId ? <TicketView_ id={ticketId} narrow /> : queue
      ) : (
        <div className="grid grid-cols-[340px_1fr] gap-8">
          {queue}
          <div className="min-w-0 max-w-[720px]">
            {ticketId ? <TicketView_ id={ticketId} narrow={false} /> : <p className="text-body text-muted">Choose a ticket from the queue.</p>}
          </div>
        </div>
      )}
    </div>
  );
}
