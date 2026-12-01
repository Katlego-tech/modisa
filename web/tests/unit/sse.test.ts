import { describe, expect, it } from "vitest";
import { parseSse, readSse } from "../../src/api/sse";

const TEXT =
  'event: session\ndata: {"session_id":"s1"}\n\n' +
  'event: token\ndata: {"text":"hi"}\n\n' +
  'event: done\r\ndata: {"session_id":"s1","awaiting_approval":false}\r\n\r\n';

function chunked(text: string, size: number): ReadableStream<Uint8Array> {
  const bytes = new TextEncoder().encode(text);
  let at = 0;
  return new ReadableStream({
    pull(controller) {
      if (at >= bytes.length) return controller.close();
      controller.enqueue(bytes.slice(at, at + size));
      at += size;
    },
  });
}

async function collect(stream: ReadableStream<Uint8Array>) {
  const out = [];
  for await (const e of readSse(stream)) out.push(e);
  return out;
}

describe("sse", () => {
  it("sse: the same events whether the stream arrives buffered or in small chunks", async () => {
    const whole = parseSse(TEXT);
    expect(whole.map((e) => e.type)).toEqual(["session", "token", "done"]);
    expect(await collect(chunked(TEXT, 3))).toEqual(whole);
    expect(await collect(chunked(TEXT, 1))).toEqual(whole);
    expect(await collect(chunked(TEXT, 10_000))).toEqual(whole);
  });

  it("sse: ignores comments and keeps event order", () => {
    const events = parseSse(': keep-alive\n\nevent: token\ndata: {"text":"a"}\n\n: ping\nevent: token\ndata: {"text":"b"}\n\n');
    expect(events).toEqual([
      { type: "token", data: { text: "a" } },
      { type: "token", data: { text: "b" } },
    ]);
  });
});
