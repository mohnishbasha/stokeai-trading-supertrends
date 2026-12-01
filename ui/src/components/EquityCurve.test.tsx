// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { buildBacktestDetail } from "../test/fixtures";
import { EquityCurve } from "./EquityCurve";

describe("EquityCurve", () => {
  it("D: draws a solid strategy line and a dashed SPY line with a text legend", () => {
    const { container } = render(<EquityCurve points={buildBacktestDetail().equity_curve} title="Curve" />);
    expect(container.querySelector(".equity__line--strategy")).not.toHaveAttribute("stroke-dasharray");
    expect(container.querySelector(".equity__line--benchmark")).toHaveAttribute("stroke-dasharray");
    expect(screen.getByText(/Strategy \(solid\): 112.25/)).toBeInTheDocument();
    expect(screen.getByText(/SPY \(dashed\): 108.50/)).toBeInTheDocument();
    expect(screen.getByRole("img")).toHaveAccessibleName(/Strategy ends at 112.25 and SPY at 108.50/);
  });

  it("D: a flat curve does not divide by zero", () => {
    const { container } = render(<EquityCurve points={[{ date: "2026-01-02", strategy: 100, benchmark: 100 }]} title="Flat" />);
    expect(container.querySelector(".equity__line--strategy")?.getAttribute("d")).not.toContain("NaN");
  });

  it("E: no points shows a sentence", () => {
    render(<EquityCurve points={[]} title="Curve" />);
    expect(screen.getByText(/No equity curve was stored/)).toBeInTheDocument();
  });
});
