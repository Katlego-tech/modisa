import { useCallback, useEffect, useRef, useState } from "react";

interface RecognitionResult {
  isFinal: boolean;
  0: { transcript: string };
}
interface RecognitionEvent {
  resultIndex: number;
  results: ArrayLike<RecognitionResult>;
}
interface Recognition {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | undefined {
  if (typeof window === "undefined") return undefined;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

export const DICTATION_ERRORS: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it in the browser's site settings.",
  "service-not-allowed": "Microphone access is blocked. Allow it in the browser's site settings.",
  "audio-capture": "No microphone was found.",
  network: "Speech recognition needs a network connection.",
  "no-speech": "No speech heard. Try again.",
};

/** Browser dictation. The transcript is appended to what is already typed and never sent. */
export function useDictation(getValue: () => string, setValue: (value: string) => void) {
  const supported = recognitionCtor() !== undefined;
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const recognition = useRef<Recognition | null>(null);
  const latest = useRef({ getValue, setValue });
  useEffect(() => {
    latest.current = { getValue, setValue };
  });

  const stop = useCallback(() => recognition.current?.stop(), []);

  const start = useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor) return;
    const base = latest.current.getValue();
    const rec = new Ctor();
    rec.continuous = true;
    rec.interimResults = true;
    rec.lang = navigator.language || "en-US";
    rec.onresult = (e) => {
      let transcript = "";
      for (let i = 0; i < e.results.length; i++) transcript += e.results[i]?.[0].transcript ?? "";
      const joiner = base === "" || /\s$/.test(base) ? "" : " ";
      latest.current.setValue(base + joiner + transcript.trim());
    };
    rec.onerror = (e) => setError(DICTATION_ERRORS[e.error] ?? "Voice input stopped. Try again.");
    rec.onend = () => {
      setListening(false);
      recognition.current = null;
    };
    setError(null);
    recognition.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      setError("Voice input stopped. Try again.");
    }
  }, []);

  useEffect(() => () => recognition.current?.abort(), []);

  return { supported, listening, error, toggle: () => (listening ? stop() : start()) };
}
