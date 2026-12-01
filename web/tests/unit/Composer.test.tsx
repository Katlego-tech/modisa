import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Composer } from "../../src/components/Composer";

describe("composer", () => {
  it("composer: typing yes sends a chat message and never calls an approve route", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const onSend = vi.fn();
    render(<Composer onSend={onSend} onStop={() => {}} busy={false} awaitingApproval />);
    expect(screen.getByText(/Typing yes does not approve/)).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "Message" }), "yes{Enter}");
    expect(onSend).toHaveBeenCalledExactlyOnceWith("yes");
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("composer: refuses a message over 2000 characters and shows the limit", async () => {
    const onSend = vi.fn();
    render(<Composer onSend={onSend} onStop={() => {}} busy={false} />);
    const box = screen.getByRole("textbox", { name: "Message" });
    await userEvent.click(box);
    await userEvent.paste("a".repeat(2001));
    expect(screen.getByText("Messages are limited to 2,000 characters.")).toBeInTheDocument();
    expect(screen.getByText("2001 / 2000")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await userEvent.type(box, "{Enter}");
    expect(onSend).not.toHaveBeenCalled();
  });
});
