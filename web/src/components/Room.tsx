import type { LabView, MachineView } from "../api/types";
import { lightState, lightWord, MachineLight } from "./MachineLight";

function Desk({
  machine,
  restarting,
  selected,
  onSelect,
}: {
  machine: MachineView;
  restarting: ReadonlySet<string>;
  selected: boolean;
  onSelect: () => void;
}) {
  const state = lightState(machine, restarting);
  return (
    <button
      type="button"
      aria-label={`${machine.machine_id}, ${lightWord(state).toLowerCase()}`}
      aria-pressed={selected}
      onClick={onSelect}
      className={`flex min-h-14 min-w-0 flex-col justify-between overflow-hidden rounded-control bg-raised p-1.5 text-left text-ink ${
        selected ? "outline-2 outline-offset-0 outline-ink" : ""
      }`}
    >
      <span className="truncate font-mono text-meta">{machine.machine_id}</span>
      <span className="truncate text-meta">
        <MachineLight state={state} />
      </span>
    </button>
  );
}

export function Room({
  lab,
  restarting,
  selectedId,
  onSelect,
}: {
  lab: LabView;
  restarting: ReadonlySet<string>;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const rows: MachineView[][] = [];
  for (let i = 0; i < lab.machines.length; i += 4) rows.push(lab.machines.slice(i, i + 4));
  const desk = (m: MachineView) => (
    <Desk key={m.machine_id} machine={m} restarting={restarting} selected={m.machine_id === selectedId} onSelect={() => onSelect(m.machine_id)} />
  );
  return (
    <section aria-label={`Lab ${lab.lab_id}`} className="overflow-hidden rounded-card border border-border bg-surface">
      <div className="bg-ink px-3 py-1.5 text-meta text-white">Front of room</div>
      <div className="p-2 nav:p-3">
        <h2 className="mb-3 font-mono text-lead font-semibold text-ink">{lab.lab_id}</h2>
        <div className="flex flex-col gap-3">
          {rows.map((row, r) => (
            <div key={r} className="grid grid-cols-[1fr_1fr_1rem_1fr_1fr] gap-x-1.5 nav:grid-cols-[1fr_1fr_1.5rem_1fr_1fr] nav:gap-x-2">
              {row.slice(0, 2).map(desk)}
              <div aria-hidden="true" />
              {row.slice(2).map(desk)}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
