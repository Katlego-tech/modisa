import type { MachineView } from "../api/types";
import { lightState, MachineLight } from "./MachineLight";

export function formatUptime(seconds: number): string {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days} d ${hours} h`;
  if (hours > 0) return `${hours} h ${minutes} m`;
  return `${minutes} m`;
}

export function formatHeartbeat(seconds: number): string {
  return seconds < 60 ? `${seconds} s ago` : `${Math.floor(seconds / 60)} min ago`;
}

function Gauge({ label, pct }: { label: string; pct: number }) {
  return (
    <div>
      <div className="flex justify-between text-body">
        <span className="text-muted">{label}</span>
        <span>{pct}%</span>
      </div>
      <div className="mt-1 h-1 rounded-full bg-rule" aria-hidden="true">
        <div className="h-1 rounded-full bg-ink" style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
      </div>
    </div>
  );
}

export function Vitals({
  machine,
  restarting,
  onAsk,
}: {
  machine: MachineView;
  restarting: ReadonlySet<string>;
  onAsk: () => void;
}) {
  return (
    <section aria-label={`Vitals for ${machine.machine_id}`} className="rounded-card border border-border bg-surface p-4">
      <h2 className="font-mono text-lead font-semibold text-ink">{machine.machine_id}</h2>
      <div className="mt-1 text-body">
        <MachineLight state={lightState(machine, restarting)} />
      </div>
      <dl className="mt-3 grid grid-cols-[6rem_1fr] gap-y-1 text-body">
        <dt className="text-muted">Hostname</dt>
        <dd className="font-mono text-meta leading-5">{machine.hostname}</dd>
        <dt className="text-muted">Lab</dt>
        <dd className="font-mono text-meta leading-5">{machine.lab_id}</dd>
        <dt className="text-muted">Uptime</dt>
        <dd>{machine.uptime_s === undefined ? "–" : formatUptime(machine.uptime_s)}</dd>
        <dt className="text-muted">Last heartbeat</dt>
        <dd>{machine.heartbeat_age_s === undefined ? "–" : formatHeartbeat(machine.heartbeat_age_s)}</dd>
      </dl>
      <div className="mt-3 flex flex-col gap-3">
        <Gauge label="CPU" pct={machine.cpu_pct} />
        <Gauge label="Memory" pct={machine.mem_pct} />
        <Gauge label="Disk" pct={machine.disk_pct} />
      </div>
      <p className="mt-3 text-meta text-muted">Synthetic machine</p>
      <button type="button" onClick={onAsk} className="mt-3 h-11 rounded-control bg-raised px-3 text-body font-medium text-ink nav:h-9">
        Ask Modisa about {machine.machine_id}
      </button>
    </section>
  );
}
