import type { MachineView } from "../api/types";

export type LightState = "healthy" | "frozen" | "restarting" | "off";

const WORD: Record<LightState, string> = { healthy: "Healthy", frozen: "Frozen", restarting: "Restarting", off: "Off" };
const COLOUR: Record<LightState, string> = {
  healthy: "bg-status-healthy",
  frozen: "bg-status-frozen",
  restarting: "bg-status-restarting",
  off: "bg-status-off",
};

export function lightState(machine: MachineView, restarting: ReadonlySet<string>): LightState {
  if (machine.power === "off") return "off";
  if (restarting.has(machine.machine_id)) return "restarting";
  return machine.state;
}

export const lightWord = (state: LightState) => WORD[state];

export function MachineLight({ state, showWord = true }: { state: LightState; showWord?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        aria-hidden="true"
        className={`inline-block size-2.5 shrink-0 rounded-full ${COLOUR[state]} ${state === "restarting" ? "pulse-light" : ""}`}
      />
      {showWord ? <span>{WORD[state]}</span> : null}
    </span>
  );
}
