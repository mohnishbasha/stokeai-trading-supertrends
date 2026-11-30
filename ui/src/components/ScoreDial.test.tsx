// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { needleAngle } from "../lib/dial";
import { ScoreDial } from "./ScoreDial";

describe("ScoreDial (C-04, TS-UI-001, TS-A11Y-006 exposes value and band)", () => {
  it("D: exposes score and band to assistive technology and prints both", () => {
    render(<ScoreDial score={78.4} band="Buy" />);
    const dial = screen.getByRole("img", { name: "Score 78.4 out of 100, band Buy" });
    expect(dial).toHaveTextContent("78.4");
    expect(dial).toHaveTextContent("Buy");
    expect(dial).toHaveClass("dial");
  });

  it("D: rotates the needle per DESIGN 5.2 and keeps it the only accent shape", () => {
    const { container } = render(<ScoreDial score={100} band="Strong Buy" />);
    const needle = container.querySelector(".dial__needle");
    expect(needle).toHaveStyle({ transform: "rotate(90deg)" });
    expect(container.querySelectorAll(".dial__needle")).toHaveLength(1);
  });

  it("needle angle runs from -90 at 0 through 0 at 50 to 90 at 100, clamped", () => {
    expect(needleAngle(0)).toBe(-90);
    expect(needleAngle(50)).toBe(0);
    expect(needleAngle(100)).toBe(90);
    expect(needleAngle(150)).toBe(90);
    expect(needleAngle(-5)).toBe(-90);
  });

  it("D: carries shape and word for the sell and buy thirds, not only tints", () => {
    const { container } = render(<ScoreDial score={10} band="Strong Sell" />);
    expect(container.querySelector('[data-shape="down"]')).not.toBeNull();
    expect(container.querySelector('[data-shape="up"]')).not.toBeNull();
    expect(container.querySelector(".dial__third--sell")).not.toBeNull();
    expect(container.querySelector(".dial__third--buy")).not.toBeNull();
    // band ticks at 20, 35, 50, 65, 80
    expect(container.querySelectorAll(".dial__tick")).toHaveLength(5);
  });

  it("D: the compact size keeps the same structure", () => {
    const { container } = render(<ScoreDial score={50} band="Neutral, leaning up" size="compact" />);
    expect(container.querySelector(".dial")).toHaveClass("dial--compact");
  });

  it("D: a missing band is announced without a band clause", () => {
    render(<ScoreDial score={42.0} band={null} />);
    expect(screen.getByRole("img", { name: "Score 42.0 out of 100" })).toBeInTheDocument();
  });

  it("E: a missing score shows Score unavailable with no needle", () => {
    const { container } = render(<ScoreDial score={null} band={null} />);
    expect(screen.getByRole("img", { name: "Score unavailable" })).toHaveTextContent(
      "Score unavailable",
    );
    expect(container.querySelector(".dial__needle")).toBeNull();
  });

  it("L: a skeleton of the same size with an empty arc", () => {
    const { container } = render(<ScoreDial score={78.4} band="Buy" loading />);
    expect(container.querySelector(".dial")).toHaveAttribute("aria-busy", "true");
    expect(container.querySelector(".dial__needle")).toBeNull();
    expect(screen.queryByText("78.4")).not.toBeInTheDocument();
  });
});
