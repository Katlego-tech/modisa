interface Props {
  supported: boolean;
  listening: boolean;
  onToggle: () => void;
  onUnsupported: () => void;
}

function MicIcon({ stop }: { stop: boolean }) {
  return stop ? (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <rect x="3.5" y="3.5" width="9" height="9" rx="1.5" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  ) : (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <rect x="5.5" y="1.5" width="5" height="8" rx="2.5" stroke="currentColor" strokeWidth="1.5" />
      <path d="M3 7.5a5 5 0 0 0 10 0M8 12.5v2" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

export function VoiceButton({ supported, listening, onToggle, onUnsupported }: Props) {
  if (!supported) {
    return (
      <button
        type="button"
        aria-disabled="true"
        aria-label="Voice input unavailable"
        onClick={onUnsupported}
        onFocus={onUnsupported}
        className="inline-flex size-11 items-center justify-center rounded-control text-muted nav:size-9"
      >
        <MicIcon stop={false} />
      </button>
    );
  }
  return (
    <button
      type="button"
      aria-pressed={listening}
      aria-label={listening ? "Stop voice input" : "Start voice input"}
      onClick={onToggle}
      className={`inline-flex h-11 items-center justify-center gap-1.5 rounded-control px-3 nav:h-9 ${
        listening ? "bg-active text-ink" : "text-ink"
      }`}
    >
      <MicIcon stop={listening} />
      {listening ? <span aria-hidden="true" className="text-meta font-medium">Listening</span> : null}
    </button>
  );
}
