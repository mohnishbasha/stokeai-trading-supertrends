// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { LevelList } from "./LevelList";

describe("LevelList (C-07, TS-UI-001)", () => {
  it("D: invalidation first, then the expected move, target, levels, fib and cloud", () => {
    const { container } = render(
      <LevelList
        invalidation={{ level: 212.4, rule: "daily close below the Supertrend line" }}
        expected1dMove={4.1}
        nextTarget={236}
        resistance={[229.5, 236]}
        support={[215.1, 208.7]}
        fib={{ "61.8": 214.2, "38.2": 220 }}
        cloud3450={[206.3, 210.8]}
      />,
    );
    const terms = Array.from(container.querySelectorAll("dt")).map((n) => n.textContent);
    expect(terms).toEqual([
      "Invalidation",
      "Expected 1-day move",
      "Next target",
      "Resistance",
      "Support",
      "Fib 38.2%",
      "Fib 61.8%",
      "34/50 cloud",
    ]);
    expect(container.querySelector(".levels__row--invalidation")).toHaveTextContent(
      "Invalidation212.40: daily close below the Supertrend line",
    );
    expect(screen.getByText(/plus or minus 4.10 \(14-day ATR/)).toBeInTheDocument();
    expect(screen.getByText("229.50, 236.00")).toBeInTheDocument();
    expect(screen.getByText("215.10, 208.70")).toBeInTheDocument();
    expect(screen.getByText("214.20")).toBeInTheDocument();
    expect(screen.getByText("206.30 to 210.80")).toBeInTheDocument();
  });

  it("D: invalidation without a rule prints the level only", () => {
    render(<LevelList invalidation={{ level: 99, rule: null }} />);
    expect(screen.getByText("99.00")).toBeInTheDocument();
  });

  it("E: missing groups are omitted, not shown as zero", () => {
    const { container } = render(
      <LevelList invalidation={{ level: null, rule: null }} expected1dMove={2} support={[]} cloud3450={[null, 3]} />,
    );
    const terms = Array.from(container.querySelectorAll("dt")).map((n) => n.textContent);
    expect(terms).toEqual(["Expected 1-day move"]);
  });

  it("E: no level data at all reads No key levels computed", () => {
    render(<LevelList />);
    expect(screen.getByText("No key levels computed")).toBeInTheDocument();
  });

  it("L: skeleton rows", () => {
    const { container } = render(<LevelList loading expected1dMove={4} />);
    expect(container.querySelectorAll(".skeleton--line").length).toBeGreaterThanOrEqual(3);
    expect(screen.queryByText(/Expected/)).not.toBeInTheDocument();
  });
});
