import { forwardRef, useEffect, useRef, useState } from "react";
import { useConversation } from "../state/ConversationProvider";
import { Composer } from "./Composer";
import { DemoIndicator } from "./DemoIndicator";
import { MessageThread } from "./MessageThread";
import { WorkingStatus } from "./WorkingStatus";

export type PanelMode = "docked" | "drawer" | "sheet";

const MODE_CLASS: Record<PanelMode, string> = {
  docked: "sticky top-[52px] h-[calc(100dvh-52px)] w-[400px] shrink-0 border-l border-border",
  drawer: "fixed inset-y-0 right-0 z-40 w-[400px] border-l border-border shadow-sheet",
  sheet: "fixed inset-0 z-40",
};

function useSpeech(on: boolean, text: string, phase: string) {
  const previous = useRef(phase);
  useEffect(() => {
    const was = previous.current;
    previous.current = phase;
    if (!on || !window.speechSynthesis) return;
    const finished = (was === "streaming" || was === "resuming") && (phase === "idle" || phase === "awaiting_approval");
    if (finished && text) window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
  }, [on, phase, text]);
  useEffect(() => {
    if (!on) window.speechSynthesis?.cancel();
  }, [on]);
}

export const ConversationPanel = forwardRef<HTMLElement, { mode: PanelMode; onClose: () => void }>(function ConversationPanel(
  { mode, onClose },
  ref,
) {
  const { activeTicket, thread, busy, send, retry, approve, decline, expire, stop, awaitingCount } = useConversation();
  const [draft, setDraft] = useState("");
  const [aloud, setAloud] = useState(false);

  const lastUser = thread.items.map((i) => i.kind).lastIndexOf("user");
  const reply = thread.items
    .slice(lastUser + 1)
    .map((i) => (i.kind === "agent" ? i.text : ""))
    .join(" ")
    .trim();
  useSpeech(aloud, reply, thread.phase);

  const machine = activeTicket?.machineId;
  const context = activeTicket ? `Working ${activeTicket.id}${machine ? ` · ${machine}` : ""}` : "No ticket open";
  const examples = activeTicket
    ? [`Work ticket ${activeTicket.id}`, ...(machine ? [`What is the status of ${machine}?`] : [])]
    : ["What is the status of ENG-1-07?", "List my open tickets"];

  return (
    <aside
      id="conversation"
      ref={ref}
      tabIndex={-1}
      aria-label="Conversation with Modisa"
      className={`flex flex-col bg-surface outline-none ${MODE_CLASS[mode]}`}
    >
      <div className="flex flex-col gap-1 border-b border-rule px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-lead font-semibold text-ink">Modisa</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close conversation"
            className="inline-flex size-11 items-center justify-center rounded-control text-ink nav:size-9"
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path d="M3.5 3.5l9 9M12.5 3.5l-9 9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
          </button>
        </div>
        <p className="truncate text-meta text-muted">{context}</p>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <DemoIndicator />
          {typeof window !== "undefined" && window.speechSynthesis ? (
            <button
              type="button"
              aria-pressed={aloud}
              onClick={() => setAloud((a) => !a)}
              className={`inline-flex h-11 items-center gap-1.5 rounded-control px-2 text-meta font-medium text-ink nav:h-8 ${aloud ? "bg-active" : ""}`}
            >
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path d="M2 6v4h3l4 3V3L5 6H2Z" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
                <path d="M11.5 5.5a3.5 3.5 0 0 1 0 5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
              </svg>
              Read aloud
            </button>
          ) : null}
        </div>
      </div>

      {thread.items.length === 0 ? (
        <div className="flex-1 overflow-y-auto p-4">
          <p className="text-body text-ink">Ask Modisa about a ticket or a machine in your labs.</p>
          <div className="mt-3 flex flex-col items-start gap-2">
            {examples.map((text) => (
              <button
                key={text}
                type="button"
                onClick={() => setDraft(text)}
                className="min-h-11 rounded-control bg-raised px-3 py-1 text-left text-body text-ink nav:min-h-9"
              >
                {text}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <MessageThread items={thread.items} onApprove={approve} onDecline={decline} onExpire={expire} onRetry={retry} />
      )}

      {busy ? <WorkingStatus key={lastUser} items={thread.items} phase={thread.phase} /> : null}

      <Composer
        value={draft}
        onChange={setDraft}
        onSend={(message) => void send(message)}
        onStop={stop}
        busy={busy}
        locked={thread.phase === "resuming"}
        awaitingApproval={awaitingCount > 0}
      />
    </aside>
  );
});
