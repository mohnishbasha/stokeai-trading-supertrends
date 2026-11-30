// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen, within } from "@testing-library/react";
import { buildDistribution } from "../test/fixtures";
import { HistogramChart } from "./HistogramChart";

describe("HistogramChart (FR-709)", () => {
  it("D: draws one bar per bin with its count, a zero line and a table of the bins", () => {
    const { container } = render(<HistogramChart distribution={buildDistribution()} title="Buys, 5 trading days" />);
    expect(container.querySelectorAll(".histogram__bar")).toHaveLength(6);
    expect(container.querySelector(".histogram__zero")).not.toBeNull();
    expect(screen.getByRole("img")).toHaveAccessibleName(/n = 23/);
    const table = screen.getByRole("table");
    expect(within(table).getByRole("rowheader", { name: "below -10" })).toBeInTheDocument();
    expect(within(table).getByRole("rowheader", { name: "+10 and above" })).toBeInTheDocument();
    expect(within(table).getAllByRole("row")).toHaveLength(7);
  });

  it("D: has no zero line when no bin starts at zero", () => {
    const { container } = render(
      <HistogramChart distribution={buildDistribution({ bins: [{ from_pct: null, to_pct: 5, count: 2 }, { from_pct: 5, to_pct: null, count: 1 }] })} title="x" />,
    );
    expect(container.querySelector(".histogram__zero")).toBeNull();
  });

  it("E: no outcomes shows a sentence with n = 0 instead of an empty chart", () => {
    const { container } = render(
      <HistogramChart distribution={buildDistribution({ bins: [{ from_pct: null, to_pct: 0, count: 0 }, { from_pct: 0, to_pct: null, count: 0 }] })} title="Sells, 1 trading days" />,
    );
    expect(container.querySelector("svg")).toBeNull();
    expect(screen.getByText(/n = 0/)).toBeInTheDocument();
  });
});
