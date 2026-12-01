import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { RuleChip } from "../../src/components/RuleChip";

describe("rule chip", () => {
  it("rule chip: shows the payload rule and links to /rules#R4", async () => {
    render(<MemoryRouter><RuleChip rule="R4" /></MemoryRouter>);
    const chip = screen.getByRole("button", { name: /^Rule R4\b/ });
    expect(chip).toHaveTextContent("R4");
    await userEvent.click(chip);
    expect(screen.getByRole("dialog", { name: "Rule R4" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Rules page/ })).toHaveAttribute("href", "/rules#R4");
  });

  it("rule chip: null rule reads Blocked by guardrail with no link", () => {
    render(<MemoryRouter><RuleChip rule={null} /></MemoryRouter>);
    expect(screen.getByText("Blocked by guardrail")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
  });
});
