import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router";
import { identityRule, rules } from "../content/rules";

type Filter = "all" | "built" | "planned";

export default function Rules() {
  const [filter, setFilter] = useState<Filter>("all");
  const [marked, setMarked] = useState<string | null>(null);
  const { hash } = useLocation();

  const built = rules.filter((r) => r.built).length;
  const planned = rules.length - built;
  const counts: Record<Filter, number> = { all: rules.length, built, planned };
  const visible = rules.filter((r) => filter === "all" || (filter === "built") === r.built);

  useEffect(() => {
    const id = decodeURIComponent(hash.replace(/^#/, ""));
    if (!id) return;
    const target = rules.some((r) => r.id === id) ? id : null;
    if (!target) return;
    const el = document.getElementById(target);
    if (!el) return;
    el.scrollIntoView({ block: "start" });
    const on = setTimeout(() => setMarked(target), 0);
    const off = setTimeout(() => setMarked(null), 2500);
    return () => {
      clearTimeout(on);
      clearTimeout(off);
    };
  }, [hash]);

  return (
    <div className="p-4 nav:p-6">
      <title>Rules · Modisa</title>
      <h1 className="text-h1 font-semibold text-ink">Rules</h1>
      <p className="mt-1 max-w-[680px] text-body text-muted">
        {rules.length} rules. {built} built and deployed, {planned} planned. Each is enforced below the model; built and
        planned are as recorded in docs/rules.md.
      </p>

      <h2 className="mt-6 text-lead font-semibold text-ink">The identity rule</h2>
      <p className="mt-1 max-w-[680px] text-lead text-ink">{identityRule}</p>

      <div className="@container mt-6">
        <div className="grid gap-4 @min-[56rem]:grid-cols-[1fr_280px] @min-[56rem]:gap-6">
          <aside aria-label="Filter and index" className="@min-[56rem]:sticky @min-[56rem]:top-[72px] @min-[56rem]:col-start-2 @min-[56rem]:row-start-1 @min-[56rem]:self-start">
            <div role="group" aria-label="Filter rules" className="inline-flex rounded-control bg-raised p-0.5">
              {(["all", "built", "planned"] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  aria-pressed={filter === f}
                  onClick={() => setFilter(f)}
                  className="min-h-11 rounded-control px-3 text-body font-medium text-ink aria-pressed:bg-surface nav:min-h-8"
                >
                  {f === "all" ? "All" : f === "built" ? "Built" : "Planned"} {counts[f]}
                </button>
              ))}
            </div>
            <nav aria-label="Rule index" className="mt-4 hidden @min-[56rem]:block">
              <ul className="flex flex-col">
                {rules.map((r) => (
                  <li key={r.id}>
                    <Link
                      to={{ hash: `#${r.id}` }}
                      aria-current={hash === `#${r.id}` ? "location" : undefined}
                      className="flex min-h-8 items-center justify-between rounded-control px-2 text-body text-ink aria-[current=location]:bg-active"
                    >
                      <span className="font-mono">{r.id}</span>
                      <span className="text-meta text-muted">{r.built ? "Built" : "Planned"}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </nav>
          </aside>

          <ul className="flex min-w-0 flex-col gap-3 @min-[56rem]:col-start-1 @min-[56rem]:row-start-1">
        {visible.map((r) => (
          <li key={r.id}>
            <article
              id={r.id}
              className={`grid scroll-mt-[72px] grid-cols-[64px_1fr] gap-x-2 rounded-card border border-border bg-surface p-4 ${
                marked === r.id ? "outline-2 outline-ink" : ""
              }`}
            >
              <h2 className="font-mono text-lead font-semibold text-ink">{r.id}</h2>
              <div className="min-w-0">
                <p className="text-lead text-ink">{r.rule}</p>
                <p className="mt-2 text-body text-muted">Covers: {r.covers}</p>
                <p className="mt-3 text-meta text-muted">Enforced by</p>
                <p className="text-body text-ink">{r.enforcedBy}</p>
                <p className="mt-2 flex flex-wrap items-start gap-2">
                  <span
                    className={`inline-flex h-6 shrink-0 items-center rounded-chip px-2 text-meta font-medium ${
                      r.built ? "bg-built-bg text-built-ink" : "bg-pill-bg text-pill-ink"
                    }`}
                  >
                    {r.built ? "Built" : "Planned"}
                  </span>
                  <span className="min-w-0 flex-1 basis-60 text-meta text-muted">{r.status}</span>
                </p>
              </div>
            </article>
          </li>
        ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
