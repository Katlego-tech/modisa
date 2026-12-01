import { describe, expect, it } from "vitest";
import { untrustedText } from "../../src/api/untrusted";

describe("untrusted", () => {
  it("untrusted: strips the wrapper and unescapes to plain text", () => {
    const wrapped = '<ticket_body untrusted="true">a &lt;b&gt; &amp;amp; &quot;q&quot; &#39;s&#39;</ticket_body>';
    expect(untrustedText(wrapped)).toBe(`a <b> &amp; "q" 's'`);
    expect(untrustedText('<ticket_note untrusted="true">note</ticket_note>')).toBe("note");
  });

  it("untrusted: a body without a wrapper is shown as is", () => {
    expect(untrustedText("just text &lt;")).toBe("just text &lt;");
  });
});
