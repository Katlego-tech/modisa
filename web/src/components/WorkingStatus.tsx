import { useEffect, useState } from "react";
import type { Item, Phase } from "../state/conversation";
import { TOOL_DOING } from "./toolNames";

/** After this long with no reply text, say why the text is late. */
const SLOW_AFTER_S = 8;

export interface Progress {
  step: string;
  stepsDone: number;
  hasText: boolean;
}

/** What the run since the technician's last message is doing, from tool events only. */
export function progressOf(items: Item[], phase: Phase): Progress {
  let from = 0;
  items.forEach((i, n) => {
    if (i.kind === "user") from = n + 1;
  });
  const run = items.slice(from);
  const tools = run.filter((i): i is Extract<Item, { kind: "tool" }> => i.kind === "tool");
  const open = [...tools].reverse().find((t) => t.status === "started");
  const stepsDone = tools.filter((t) => t.status === "finished").length;
  const hasText = run.some((i) => i.kind === "agent");
  let step: string;
  if (phase === "resuming") step = "Carrying out your decision";
  else if (open) step = TOOL_DOING[open.name] ?? open.name;
  else if (phase === "sending" && run.length === 0) step = "Sending your message";
  else if (hasText) step = "Writing the reply";
  else if (stepsDone > 0) step = "Checking the reply before it is shown";
  else step = "Reading your message";
  return { step, stepsDone, hasText };
}

/** Shown under the thread while a run is in flight, so a 40-second wait never looks frozen. */
export function WorkingStatus({ items, phase }: { items: Item[]; phase: Phase }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const { step, stepsDone, hasText } = progressOf(items, phase);
  return (
    <div className="flex flex-col gap-1 border-t border-rule px-4 py-2">
      <div className="flex items-center gap-2">
        <span aria-hidden="true" className="pulse-light size-2 shrink-0 rounded-full bg-status-restarting" />
        <p role="status" className="min-w-0 flex-1 truncate text-body font-medium text-ink">
          {step}
          {stepsDone > 0 ? <span className="font-normal text-muted"> · {stepsDone === 1 ? "1 step done" : `${stepsDone} steps done`}</span> : null}
        </p>
        <span aria-hidden="true" className="text-meta text-muted">
          {seconds} s
        </span>
      </div>
      {!hasText && seconds >= SLOW_AFTER_S ? (
        <p className="text-meta text-muted">The reply appears once Modisa's output check passes. This can take up to a minute.</p>
      ) : null}
    </div>
  );
}
