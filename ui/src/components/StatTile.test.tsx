// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { StatTile } from "./StatTile";

describe("StatTile (C-35, TS-UI-024)", () => {
  it("D: shows the value with n beside it", () => {
    const { container } = render(<StatTile label="Hit rate" value="54.0%" n={1500} small={false} hint="A hit is a win" />);
    expect(screen.getByText("54.0%")).toBeInTheDocument();
    expect(screen.getByText("n = 1,500")).toBeInTheDocument();
    expect(screen.queryByText("Small sample")).not.toBeInTheDocument();
    expect(container.firstChild).toHaveAttribute("title", "A hit is a win");
    expect(container.firstChild).not.toHaveClass("stat-tile--small");
  });

  it("D: under 20 samples adds the Small sample badge, the hint and the quieter value class", () => {
    const { container } = render(<StatTile label="Hit rate" value="54.0%" n={12} small />);
    expect(screen.getByText("Small sample")).toBeInTheDocument();
    expect(screen.getByText(/Fewer than 20 samples/)).toBeInTheDocument();
    expect(container.firstChild).toHaveClass("stat-tile--small");
  });

  it("E: n = 0 shows n/a, never the value", () => {
    render(<StatTile label="Hit rate" value="0.0%" n={0} small />);
    expect(screen.getByText("n/a")).toBeInTheDocument();
    expect(screen.queryByText("0.0%")).not.toBeInTheDocument();
    expect(screen.getByText("n = 0")).toBeInTheDocument();
  });
});
