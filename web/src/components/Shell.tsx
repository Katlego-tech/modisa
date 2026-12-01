import { useEffect, useRef, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { useConversation } from "../state/ConversationProvider";
import { ConversationPanel } from "./ConversationPanel";
import { MobileMenu } from "./MobileMenu";
import { Navbar } from "./Navbar";

const CLOSED_KEY = "modisa.panel.closed";
const SCREENS: Array<[string, string]> = [
  ["/tickets", "Tickets"],
  ["/fleet", "Fleet"],
  ["/rules", "Rules"],
  ["/stress-test", "Stress test"],
  ["/about", "About"],
];

function readClosed(): boolean {
  try {
    return localStorage.getItem(CLOSED_KEY) === "1";
  } catch {
    return false;
  }
}

function writeClosed(closed: boolean) {
  try {
    localStorage.setItem(CLOSED_KEY, closed ? "1" : "0");
  } catch {
    // remembering the choice is a convenience only
  }
}

export function Shell() {
  const { me, signOut } = useAuth();
  const { panelOpen, setPanelOpen, awaitingCount, reset } = useConversation();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const wide = useMediaQuery("(min-width: 1100px)");
  const narrow = useMediaQuery("(max-width: 899px)");
  const [menuOpen, setMenuOpen] = useState(false);
  const [closedPref, setClosedPref] = useState(readClosed);
  const menuButton = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const trigger = useRef<HTMLElement | null>(null);

  const onWorkRoute = /^\/(tickets|fleet)(\/|$)/.test(pathname);
  const dockedOpen = panelOpen ?? (onWorkRoute && !closedPref);
  const open = wide ? dockedOpen : (panelOpen ?? false);
  const screen = SCREENS.find(([p]) => pathname.startsWith(p))?.[1] ?? "Modisa";

  useEffect(() => {
    if (!wide) setPanelOpen(null);
  }, [pathname, wide, setPanelOpen]);
  useEffect(() => {
    setPanelOpen(null);
  }, [onWorkRoute, setPanelOpen]);

  const overlay = open && !wide;
  useEffect(() => {
    if (!overlay) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    trigger.current = opener;
    panelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) setPanelOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      trigger.current?.focus();
    };
  }, [overlay, setPanelOpen]);

  const setOpen = (next: boolean) => {
    setPanelOpen(next);
    if (wide && onWorkRoute) {
      setClosedPref(!next);
      writeClosed(!next);
    }
  };

  const closeMenu = () => {
    setMenuOpen(false);
    queueMicrotask(() => menuButton.current?.focus());
  };
  const doSignOut = () => {
    setMenuOpen(false);
    reset();
    signOut();
    navigate("/signin");
  };
  const name = me?.display_name ?? null;

  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-control focus:bg-surface focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-30 h-[52px] border-b border-rule bg-ground">
        <Navbar
          ref={menuButton}
          narrow={narrow}
          screen={screen}
          name={name}
          panelOpen={open}
          onTogglePanel={() => setOpen(!open)}
          onSignOut={doSignOut}
          onOpenMenu={() => setMenuOpen(true)}
          menuOpen={menuOpen}
        />
      </header>
      {menuOpen && narrow ? <MobileMenu name={name} onClose={closeMenu} onSignOut={doSignOut} /> : null}
      <div className="flex flex-1 items-start">
        <main id="main" tabIndex={-1} className={`min-w-0 flex-1 outline-none ${narrow ? "pb-24" : ""}`}>
          <Outlet />
        </main>
        {wide && open ? <ConversationPanel ref={panelRef} mode="docked" onClose={() => setOpen(false)} /> : null}
        {wide && !open ? (
          <div className="sticky top-[52px] flex h-[calc(100dvh-52px)] w-11 shrink-0 flex-col items-center border-l border-border bg-surface pt-3">
            <button
              type="button"
              onClick={() => setOpen(true)}
              aria-label={awaitingCount > 0 ? `Open conversation, ${awaitingCount} restart awaiting approval` : "Open conversation"}
              className="flex items-center gap-2 rounded-control px-1 py-2 text-body font-medium text-ink [writing-mode:vertical-rl]"
            >
              Conversation
              {awaitingCount > 0 ? (
                <span aria-hidden="true" className="rounded-chip bg-primary px-1 text-meta text-white">
                  {awaitingCount}
                </span>
              ) : null}
            </button>
          </div>
        ) : null}
      </div>
      {overlay && !narrow ? (
        <>
          <div aria-hidden="true" onClick={() => setOpen(false)} className="fixed inset-0 z-30 bg-ink/40" />
          <ConversationPanel ref={panelRef} mode="drawer" onClose={() => setOpen(false)} />
        </>
      ) : null}
      {overlay && narrow ? <ConversationPanel ref={panelRef} mode="sheet" onClose={() => setOpen(false)} /> : null}
      {narrow && !open ? (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="fixed bottom-4 right-4 z-20 size-12 rounded-full bg-primary text-meta font-medium text-white"
        >
          <span className="sr-only">Ask Modisa</span>
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true" className="mx-auto">
            <path d="M3 4h14v9H8l-4 3v-3H3V4Z" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
          </svg>
        </button>
      ) : null}
    </div>
  );
}
