const WRAPPER = /^\s*<ticket_(?:body|note)\b[^>]*>([\s\S]*)<\/ticket_(?:body|note)>\s*$/;

/** Ticket text arrives wrapped and HTML-escaped. Strip the wrapper and undo the five entities
 *  with plain string replaces; the result is shown as a React text child and nothing else. */
export function untrustedText(wrapped: string): string {
  const match = WRAPPER.exec(wrapped);
  if (!match) return wrapped;
  return (match[1] ?? "")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&amp;/g, "&");
}
