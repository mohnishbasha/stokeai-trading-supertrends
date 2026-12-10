// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { EmptyState } from "./EmptyState";

describe("EmptyState (C-10, TS-UI-001)", () => {
  it("D: title and body in a status region", () => {
    render(<EmptyState title="No picks today" body="No ticker passed every gate." />);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("No picks today");
    expect(status).toHaveTextContent("No ticker passed every gate.");
  });

  it("D: an optional action button", async () => {
    const onClick = vi.fn();
    render(<EmptyState title="Empty" action={{ label: "Add a ticker", onClick }} />);
    await userEvent.click(screen.getByRole("button", { name: "Add a ticker" }));
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("D: an optional decorative icon", () => {
    const { container } = render(<EmptyState title="Empty" icon="info" />);
    expect(container.querySelector('[data-shape="info"]')).toHaveAttribute("aria-hidden", "true");
  });

  it("D: no icon and no body", () => {
    const { container } = render(<EmptyState title="Only a title" />);
    expect(container.querySelector("svg")).toBeNull();
    expect(container.querySelector(".empty__body")).toBeNull();
  });
});
