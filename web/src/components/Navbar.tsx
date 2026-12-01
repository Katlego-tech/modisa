import { forwardRef } from "react";
import { NavLink } from "react-router";
import { DemoIndicator } from "./DemoIndicator";
import { Mark } from "./Mark";
import { SyntheticBadge } from "./SyntheticBadge";

export const NAV_LINKS = [
  { to: "/tickets", label: "Tickets" },
  { to: "/fleet", label: "Fleet" },
  { to: "/rules", label: "Rules" },
  { to: "/stress-test", label: "Stress test" },
  { to: "/about", label: "About" },
] as const;

export function MainNav({ large = false, onNavigate }: { large?: boolean; onNavigate?: () => void }) {
  return (
    <nav aria-label="Main" className={large ? "flex flex-col" : "flex items-center gap-1"}>
      {NAV_LINKS.map((l) => (
        <NavLink
          key={l.to}
          to={l.to}
          onClick={onNavigate}
          className={
            large
              ? "flex min-h-12 items-center rounded-control px-3 text-lead text-ink aria-[current=page]:bg-active aria-[current=page]:font-medium"
              : "flex h-8 items-center rounded-control px-3 text-body text-ink aria-[current=page]:bg-active aria-[current=page]:font-medium"
          }
        >
          {l.label}
        </NavLink>
      ))}
    </nav>
  );
}

interface Props {
  narrow: boolean;
  screen: string;
  name: string | null;
  panelOpen: boolean;
  onTogglePanel: () => void;
  onSignOut: () => void;
  onOpenMenu: () => void;
  menuOpen: boolean;
}

const ICON_BUTTON = "inline-flex size-11 items-center justify-center rounded-control text-ink";
const BAR_BUTTON = "h-11 rounded-control px-3 text-body font-medium text-ink nav:h-8";

export const Navbar = forwardRef<HTMLButtonElement, Props>(function Navbar(
  { narrow, screen, name, panelOpen, onTogglePanel, onSignOut, onOpenMenu, menuOpen },
  menuButton,
) {
  const toggle = (
    <button
      type="button"
      aria-expanded={panelOpen}
      aria-controls="conversation"
      onClick={onTogglePanel}
      className={`${BAR_BUTTON} ${panelOpen ? "bg-active" : ""}`}
    >
      Conversation
    </button>
  );
  return (
    <div className="flex h-full items-center gap-3 px-4">
      <Mark />
      {narrow ? (
        <>
          <span className="min-w-0 flex-1 text-body font-medium text-ink">{screen}</span>
          <button
            type="button"
            aria-label="Conversation"
            aria-expanded={panelOpen}
            aria-controls="conversation"
            onClick={onTogglePanel}
            className={`${ICON_BUTTON} ${panelOpen ? "bg-active" : ""}`}
          >
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path d="M3 4h14v9H8l-4 3v-3H3V4Z" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
            </svg>
          </button>
          <button
            ref={menuButton}
            type="button"
            aria-label="Open menu"
            aria-expanded={menuOpen}
            aria-controls="menu-sheet"
            onClick={onOpenMenu}
            className={ICON_BUTTON}
          >
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path d="M3 5.5h14M3 10h14M3 14.5h14" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
          </button>
        </>
      ) : (
        <>
          <MainNav />
          <div className="ml-auto flex items-center gap-3">
            <DemoIndicator />
            <SyntheticBadge />
            {name ? <span className="text-body text-muted">{name}</span> : null}
            <button type="button" onClick={onSignOut} className={BAR_BUTTON}>
              Sign out
            </button>
            {toggle}
          </div>
        </>
      )}
    </div>
  );
});
