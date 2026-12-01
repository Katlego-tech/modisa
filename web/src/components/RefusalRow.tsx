import type { RuleId } from "../api/types";
import { RuleChip } from "./RuleChip";

const SOURCE = { tool: "Tool check", guardrail: "Guardrail", approve: "Approve step" } as const;

export function RefusalRow({
  rule,
  message,
  source,
}: {
  rule: RuleId | null;
  message: string;
  source?: keyof typeof SOURCE;
}) {
  return (
    <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
      <RuleChip rule={rule} />
      <p className="min-w-0 flex-1 basis-40 break-words text-body text-ink">{message}</p>
      {source ? <p className="basis-full text-meta text-muted">{SOURCE[source]}</p> : null}
    </div>
  );
}
