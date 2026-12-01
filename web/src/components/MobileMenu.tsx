import { useEffect, useRef } from "react";
import { DemoIndicator } from "./DemoIndicator";
import { MainNav } from "./Navbar";
import { SyntheticBadge } from "./SyntheticBadge";

const FOCUSABLE = 'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])';

interface Props {
  name: string | null;
  onClose: () => void;
  onSignOut: () => void;
}

/** Full-screen menu sheet: focus stays inside, Escape closes, the page behind does not scroll. */
export function MobileMenu({ name, onClose, onSignOut }: Props) {
  const sheet = useRef<HTMLDivElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeButton.current?.focus();
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      onClose();
      return;
    }
    if (e.key !== "Tab" || !sheet.current) return;
    const items = Array.from(sheet.current.querySelectorAll<HTMLElement>(FOCUSABLE));
    const first = items[0];
    const last = items[items.length - 1];
    if (!first || !last) return;
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  return (
    <div
      id="menu-sheet"
      ref={sheet}
      role="dialog"
      aria-modal="true"
      aria-label="Menu"
      onKeyDown={onKeyDown}
      className="fixed inset-0 z-50 flex flex-col overflow-y-auto bg-ground p-4 shadow-sheet"
    >
      <div className="flex items-center justify-between">
        <span className="text-lead font-semibold text-ink">Menu</span>
        <button ref={closeButton} type="button" onClick={onClose} className="h-12 rounded-control px-3 text-body font-medium text-ink">
          Close menu
        </button>
      </div>
      <div className="mt-2">
        <MainNav large onNavigate={onClose} />
      </div>
      <div className="mt-6 flex flex-col items-start gap-3 border-t border-rule pt-4">
        {name ? <p className="text-body text-muted">{name}</p> : null}
        <DemoIndicator />
        <SyntheticBadge />
        <button type="button" onClick={onSignOut} className="h-12 rounded-control bg-raised px-4 text-body font-medium text-ink">
          Sign out
        </button>
      </div>
    </div>
  );
}
