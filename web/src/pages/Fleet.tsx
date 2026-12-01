import { useMemo } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { isRefusal, type LabView } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { Bars, LoadError } from "../components/LoadError";
import { RefusalRow } from "../components/RefusalRow";
import { Room } from "../components/Room";
import { SyntheticBadge } from "../components/SyntheticBadge";
import { Vitals } from "../components/Vitals";
import { useAsync } from "../hooks/useAsync";
import { useConversation } from "../state/ConversationProvider";

const frozenCount = (lab: LabView) => lab.machines.filter((m) => m.state === "frozen").length;

export default function Fleet() {
  const { labId } = useParams();
  const [params, setParams] = useSearchParams();
  const { client } = useAuth();
  const { restarting, fleetVersion, setPanelOpen, send } = useConversation();

  // A new fleetVersion gives the callbacks a new identity, which makes useAsync fetch again.
  const loadFleet = useMemo(() => () => client.fleet(), [client, fleetVersion]); // eslint-disable-line react-hooks/exhaustive-deps
  const loadLab = useMemo(
    () => () => (labId ? client.lab(labId) : Promise.resolve(null)),
    [client, labId, fleetVersion], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const fleet = useAsync(loadFleet, true);
  const lab = useAsync(loadLab, true);

  const all = fleet.data && !isRefusal(fleet.data) ? fleet.data : null;
  const refused = lab.data && isRefusal(lab.data) ? lab.data : null;
  const shown: LabView[] = labId ? (lab.data && !isRefusal(lab.data) ? [lab.data] : []) : (all ?? []);
  const selectedId = params.get("machine");
  const selected = shown.flatMap((l) => l.machines).find((m) => m.machine_id === selectedId) ?? null;

  const select = (id: string) => setParams({ machine: id }, { replace: true });
  const machines = all?.reduce((n, l) => n + l.machines.length, 0) ?? 0;
  const frozen = all?.reduce((n, l) => n + frozenCount(l), 0) ?? 0;
  const frozenList = (all ?? []).flatMap((l) => l.machines).filter((m) => m.state === "frozen" && !restarting.has(m.machine_id));

  const labLink = "flex shrink-0 min-h-11 items-center gap-1 justify-center @min-[60rem]:flex-col @min-[60rem]:items-start @min-[60rem]:gap-0 rounded-control px-3 text-ink aria-[current=page]:bg-active nav:min-h-12";

  return (
    <div className="p-4 nav:p-6">
      <title>Fleet · Modisa</title>
      <div className="flex items-center gap-3">
        <h1 className="text-h1 font-semibold text-ink">Fleet</h1>
        <SyntheticBadge />
      </div>
      {all ? (
        <p className="mt-1 text-body text-muted">
          {all.length} labs · {machines} synthetic machines · {frozen} frozen
        </p>
      ) : null}

      {fleet.error || lab.error ? (
        <div className="mt-4">
          <LoadError message="Could not load the fleet." onRetry={() => { fleet.reload(); lab.reload(); }} />
        </div>
      ) : !all && !refused ? (
        <Bars rows={6} className="mt-4" />
      ) : (
        <div className="@container mt-4">
          <div className="grid gap-6 @min-[60rem]:grid-cols-[220px_1fr_300px]">
            <nav aria-label="Labs" className="flex gap-2 overflow-x-auto whitespace-nowrap @min-[60rem]:flex-col @min-[60rem]:gap-0 @min-[60rem]:overflow-visible">
              <Link to="/fleet" aria-current={!labId ? "page" : undefined} className={labLink}>
                <span className="text-body font-medium">All labs</span>
              </Link>
              {(all ?? []).map((l) => (
                <Link key={l.lab_id} to={`/fleet/${l.lab_id}`} aria-current={labId === l.lab_id ? "page" : undefined} className={labLink}>
                  <span className="font-mono text-body font-medium">{l.lab_id}</span>
                  <span className="text-meta text-muted @min-[60rem]:hidden">· {frozenCount(l)} frozen</span>
                  <span className="hidden text-meta text-muted @min-[60rem]:block">
                    {l.machines.length} machines · {frozenCount(l)} frozen
                  </span>
                </Link>
              ))}
            </nav>

            <div className="flex min-w-0 flex-col gap-4">
              {refused ? (
                <div className="rounded-card border border-border bg-surface p-4">
                  <RefusalRow rule={refused.rule} message={refused.message} />
                </div>
              ) : (
                shown.map((l) => (
                  <Room key={l.lab_id} lab={l} restarting={restarting} selectedId={selectedId} onSelect={select} />
                ))
              )}
            </div>

            <div className="min-w-0">
              {selected ? (
                <Vitals
                  machine={selected}
                  restarting={restarting}
                  onAsk={() => {
                    setPanelOpen(true);
                    void send(`What is the status of ${selected.machine_id}?`, { withoutTicket: true });
                  }}
                />
              ) : (
                <div className="rounded-card border border-border bg-surface p-4">
                  <p className="text-body text-ink">Choose a machine to see its vitals.</p>
                  {frozenList.length > 0 ? (
                    <>
                      <h2 className="mt-3 text-body font-semibold text-ink">Frozen machines</h2>
                      <ul className="mt-1">
                        {frozenList.map((m) => (
                          <li key={m.machine_id}>
                            <Link
                              to={`/fleet/${m.lab_id}?machine=${m.machine_id}`}
                              className="inline-flex min-h-9 items-center font-mono text-meta underline"
                            >
                              {m.machine_id}
                            </Link>
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : null}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
