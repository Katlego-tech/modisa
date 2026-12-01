import type { StreamEvent } from "./types";

const TYPES = new Set(["session", "token", "tool", "refusal", "pending_action", "decision", "done", "error"]);

/** One SSE block (the text between blank lines) as a typed event, or null for comments and noise. */
function parseBlock(block: string): StreamEvent | null {
  let type = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line === "" || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") type = value;
    else if (field === "data") data.push(value);
  }
  if (!TYPES.has(type) || data.length === 0) return null;
  try {
    return { type, data: JSON.parse(data.join("\n")) } as StreamEvent;
  } catch {
    return null;
  }
}

/** Splits buffered text into complete blocks and the unfinished rest. */
function takeBlocks(buffer: string): { blocks: string[]; rest: string } {
  const text = buffer.replace(/\r\n/g, "\n");
  const parts = text.split("\n\n");
  const rest = parts.pop() ?? "";
  return { blocks: parts, rest };
}

export function parseSse(text: string): StreamEvent[] {
  const { blocks, rest } = takeBlocks(text);
  if (rest.trim() !== "") blocks.push(rest);
  return blocks.map(parseBlock).filter((e): e is StreamEvent => e !== null);
}

/** Incremental parser: the same events whether the body arrives whole or in tiny pieces. */
export async function* readSse(stream: ReadableStream<Uint8Array>): AsyncGenerator<StreamEvent> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const { blocks, rest } = takeBlocks(buffer);
      buffer = rest;
      for (const block of blocks) {
        const event = parseBlock(block);
        if (event) yield event;
      }
    }
    buffer += decoder.decode();
    for (const event of parseSse(buffer)) yield event;
  } finally {
    reader.releaseLock();
  }
}
