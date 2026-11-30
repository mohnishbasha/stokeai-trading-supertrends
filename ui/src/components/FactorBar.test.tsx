// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FactorBar } from "./FactorBar";

const base = {
  factorId: "supertrend",
  label: "Supertrend",
  contribution: 23.4,
  score: 100,
  weight: 23.4,
  quality: "ok",
  reasons: ["Daily Supertrend up", "Fresh flip 3 bars ago"],
  maxAbs: 23.4,
} as const;

describe("FactorBar (C-06, TS-UI-001)", () => {
  it("D: positive bar right of the axis with a printed sign and a spoken row", () => {
    const { container } = render(<FactorBar {...base} />);
    const row = container.querySelector(".factor");
    expect(row).toHaveTextContent("+23.4");
    expect(screen.getByText("Supertrend, contribution plus 23.4, score 100.0, weight 23.4")).toHaveClass(
      "sr-only",
    );
    const bar = container.querySelector(".factor__bar");
    expect(bar).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelector(".factor__fill--pos")).toHaveStyle({ width: "50%" });
  });

  it("D: negative bar left of the axis, minus announced in words", () => {
    const { container } = render(<FactorBar {...base} contribution={-4.2} score={-40} />);
    expect(container.querySelector(".factor__value")).toHaveTextContent("-4.2");
    expect(screen.getByText(/contribution minus 4.2/)).toBeInTheDocument();
    const fill = container.querySelector(".factor__fill--neg");
    expect(fill).not.toBeNull();
    expect(Number.parseFloat((fill as HTMLElement).style.width)).toBeCloseTo((4.2 / 23.4) * 50, 3);
  });

  it("D: a zero scale draws no bar width", () => {
    const { container } = render(<FactorBar {...base} contribution={0} maxAbs={0} />);
    expect(container.querySelector(".factor__fill")).toHaveStyle({ width: "0%" });
  });

  it("F: the chevron is a disclosure with aria-expanded and aria-controls", async () => {
    render(<FactorBar {...base} />);
    const toggle = screen.getByRole("button", { name: "Reasons for Supertrend" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Fresh flip 3 bars ago")).not.toBeInTheDocument();
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const panel = document.getElementById(toggle.getAttribute("aria-controls") ?? "");
    expect(panel).toHaveTextContent("Fresh flip 3 bars ago");
    expect(panel).toHaveTextContent("Score 100.0, weight 23.4");
    await userEvent.keyboard("{Enter}");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  it("D: no reasons means no disclosure button", () => {
    render(<FactorBar {...base} reasons={[]} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("D: degraded quality adds a degraded tag", () => {
    render(<FactorBar {...base} quality="degraded" />);
    expect(screen.getByText("degraded")).toHaveClass("factor__tag");
  });

  it("E: missing quality reads Not available with an empty bar and weight 0", () => {
    const { container } = render(<FactorBar {...base} quality="missing" score={null} weight={null} contribution={0} />);
    expect(container.querySelector(".factor__value")).toHaveTextContent("Not available");
    expect(screen.getByText("Supertrend, not available, weight 0")).toBeInTheDocument();
    expect(container.querySelector(".factor__fill")).toBeNull();
  });

  it("L: a skeleton bar", () => {
    const { container } = render(<FactorBar {...base} loading />);
    expect(container.querySelector(".skeleton--line")).not.toBeNull();
    expect(screen.queryByText("+23.4")).not.toBeInTheDocument();
  });
});
