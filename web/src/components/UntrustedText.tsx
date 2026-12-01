import { untrustedText } from "../api/untrusted";

/** Ticket text as a quote. The wrapper is stripped, the content is a React text child only. */
export function UntrustedText({ wrapped }: { wrapped: string }) {
  return (
    <blockquote className="whitespace-pre-wrap break-words rounded-r-control border-l-[3px] border-control bg-raised px-3 py-2 text-body text-ink">
      {untrustedText(wrapped)}
    </blockquote>
  );
}
