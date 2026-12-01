import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApproveControl } from "../../src/components/ApproveControl";
import type { PendingItem } from "../../src/state/conversation";

const T0 = Date.parse("2026-12-01T10:00:00Z");
const item = (patch: Partial<PendingItem> = {}): PendingItem => ({
  kind: "pending",
  id: 1,
  local: "pending",
  action: { action_id: "act-1", machine_id: "ENG-1-07", ticket_id: "TK-0001", status: "PENDING", expires_at: "2026-12-01T10:05:00Z" },
  ...patch,
});
const noop = () => {};

describe("approve control", () => {
  it("approve control: renders Approve and Decline for a pending action", () => {
    render(<ApproveControl item={item()} onApprove={noop} onDecline={noop} now={() => T0} />);
    expect(screen.getByRole("group", { name: "Restart ENG-1-07 for TK-0001" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Decline" })).toBeEnabled();
    expect(screen.getByText("in 5:00")).toBeInTheDocument();
  });

  it("approve control: both disabled after expires_at", () => {
    const onApprove = vi.fn();
    render(<ApproveControl item={item()} onApprove={onApprove} onDecline={noop} now={() => T0 + 301_000} />);
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Decline" })).toBeDisabled();
    expect(screen.getByText(/Expired\. Ask Modisa again/)).toBeInTheDocument();
  });

  it("approve control: disabled after use and shows the recorded outcome", () => {
    const { rerender } = render(<ApproveControl item={item({ local: "approving" })} onApprove={noop} onDecline={noop} now={() => T0} />);
    expect(screen.getByRole("button", { name: "Approving…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Decline" })).toBeDisabled();
    const outcome = { action_id: "act-1", status: "APPROVED" as const, machine_id: "ENG-1-07", machine_state: "healthy" as const, audit_id: "sess-1#t#1" };
    rerender(<ApproveControl item={item({ local: "approved", outcome })} onApprove={noop} onDecline={noop} now={() => T0} />);
    expect(screen.getByText("Approved")).toBeInTheDocument();
    expect(screen.getByText(/now reads healthy/)).toBeInTheDocument();
    expect(screen.getByText("Audit sess-1#t#1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });
  it("approve control: a cancelled proposal shows its reason with both buttons disabled", () => {
    const onApprove = vi.fn();
    render(
      <ApproveControl
        item={item({ local: "cancelled", cancelReason: "Cancelled: a guardrail blocked the reply after this restart was proposed." })}
        onApprove={onApprove}
        onDecline={noop}
        now={() => T0}
      />,
    );
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Decline" })).toBeDisabled();
    expect(screen.getByText(/Cancelled: a guardrail blocked/)).toBeInTheDocument();
    expect(onApprove).not.toHaveBeenCalled();
  });
});
