import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import { findRule } from "../content/rules";

const PAIR = "bg-refusal-bg text-refusal-ink";

export function RuleChip({ rule }: { rule: string | null }) {
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const popoverId = useId();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        // Captured first and marked handled, so the panel sheet behind the popover stays open.
        e.preventDefault();
        setOpen(false);
        button.current?.focus();
      }
    };
    const onDown = (e: MouseEvent) => {
      if (wrap.current && !wrap.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open]);

  if (rule === null) {
    return <span className={`inline-flex h-6 items-center rounded-chip px-2 text-meta font-medium ${PAIR}`}>Blocked by guardrail</span>;
  }
  const content = findRule(rule);
  return (
    <span ref={wrap} className="relative inline-block">
      <button
        ref={button}
        type="button"
        aria-label={content ? `Rule ${rule}, ${content.covers}` : `Rule ${rule}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? popoverId : undefined}
        onClick={() => setOpen((o) => !o)}
        className={`inline-flex h-6 items-center rounded-chip px-2 font-mono text-meta font-medium ${PAIR}`}
      >
        {rule}
      </button>
      {open ? (
        <div
          id={popoverId}
          role="dialog"
          aria-label={`Rule ${rule}`}
          className="absolute left-0 top-full z-50 mt-1 w-[min(20rem,calc(100vw-2rem))] rounded-card border border-border bg-surface p-3 text-left shadow-sheet"
        >
          {content ? (
            <>
              <p className="text-body text-ink">{content.rule}</p>
              <p className="mt-2 text-meta text-ink">Enforced by: {content.enforcedBy}</p>
              <p className="mt-2 text-meta text-ink">Status: {content.built ? "Built" : "Planned"}</p>
              <p className="text-meta text-muted">{content.status}</p>
            </>
          ) : (
            <p className="text-body text-ink">No description for this rule is recorded.</p>
          )}
          <Link to={`/rules#${rule}`} onClick={() => setOpen(false)} className="mt-2 inline-block text-body font-medium text-ink underline">
            Read {rule} on the Rules page
          </Link>
        </div>
      ) : null}
    </span>
  );
}
