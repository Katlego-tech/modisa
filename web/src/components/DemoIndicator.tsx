import { config } from "../config";

export function DemoIndicator() {
  if (config.api !== "demo") return null;
  return (
    <span className="inline-flex h-6 whitespace-nowrap items-center rounded-full border border-ink px-2 text-meta font-medium text-ink">
      Demo data, not the live agent
    </span>
  );
}
