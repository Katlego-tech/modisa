import { useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { MAX_MESSAGE_CHARS } from "../api/types";
import { useDictation } from "../hooks/useDictation";
import { VoiceButton } from "./VoiceButton";

interface Props {
  onSend: (message: string) => void;
  onStop: () => void;
  /** sending, streaming or resuming: Send becomes Stop. */
  busy: boolean;
  /** resuming only: the box is read-only while the decision is replayed. */
  locked?: boolean;
  awaitingApproval?: boolean;
  value?: string;
  onChange?: (value: string) => void;
}

const UNSUPPORTED = "Voice input needs a browser with speech recognition, such as Chrome or Edge. Type instead.";

export function Composer({ onSend, onStop, busy, locked = false, awaitingApproval = false, value, onChange }: Props) {
  const [inner, setInner] = useState("");
  const text = value ?? inner;
  const setText = (v: string) => (onChange ? onChange(v) : setInner(v));
  const [unsupportedShown, setUnsupportedShown] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const dictation = useDictation(() => text, setText);

  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [text]);

  const over = text.length > MAX_MESSAGE_CHARS;
  const trimmed = text.trim();

  const submit = () => {
    if (busy || over || trimmed === "") return;
    onSend(trimmed);
    setText("");
  };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  const notice = dictation.error ?? (!dictation.supported && unsupportedShown ? UNSUPPORTED : null);

  return (
    <div className="border-t border-border bg-surface p-3">
      {awaitingApproval ? (
        <p className="mb-2 text-meta text-muted">Typing yes does not approve. Use the Approve button on the restart card.</p>
      ) : null}
      <form
        aria-label="Message Modisa"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <label htmlFor="composer-message" className="sr-only">
          Message
        </label>
        <textarea
          id="composer-message"
          ref={area}
          rows={2}
          value={text}
          readOnly={locked}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          aria-describedby={over ? "composer-limit" : undefined}
          className="block w-full resize-none rounded-control border border-control bg-surface px-3 py-2 text-body text-ink"
        />
        {text.length > 1800 ? (
          <p className={`mt-1 text-meta tabular-nums ${over ? "text-refusal-ink" : "text-muted"}`}>
            {text.length} / {MAX_MESSAGE_CHARS}
          </p>
        ) : null}
        {over ? (
          <p id="composer-limit" className="text-meta text-refusal-ink">
            Messages are limited to 2,000 characters.
          </p>
        ) : null}
        <div className="mt-2 flex items-center justify-between gap-2">
          <VoiceButton
            supported={dictation.supported}
            listening={dictation.listening}
            onToggle={dictation.toggle}
            onUnsupported={() => setUnsupportedShown(true)}
          />
          {busy ? (
            <button type="button" onClick={onStop} className="h-11 rounded-control bg-raised px-4 text-body font-medium text-ink nav:h-9">
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={over || trimmed === ""}
              className="h-11 rounded-control bg-primary px-4 text-body font-medium text-white disabled:opacity-50 nav:h-9"
            >
              Send
            </button>
          )}
        </div>
        {notice ? (
          <p role="status" className="mt-1 text-meta text-muted">
            {notice}
          </p>
        ) : null}
      </form>
    </div>
  );
}
