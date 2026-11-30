// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { Badge, BandBadge } from "./Badge";

describe("Badge (C-03, TS-UI-001)", () => {
  it.each([
    ["buy", "Strong Buy", "up"],
    ["sell", "Sell", "down"],
    ["neutral", "Neutral", "bar"],
  ] as const)("D: %s always carries its shape and word", (kind, label, shape) => {
    const { container } = render(<Badge kind={kind} label={label} showShape={false} />);
    const badge = container.querySelector(".badge");
    expect(badge).toHaveClass(`badge--${kind}`);
    expect(badge).toHaveTextContent(label);
    // Shape is mandatory for buy, sell and neutral even when showShape is false.
    expect(badge?.querySelector(`[data-shape="${shape}"]`)).toHaveAttribute("aria-hidden", "true");
  });

  it("D: info and warn show a shape only when asked", () => {
    const { container, rerender } = render(<Badge kind="info" label="Template" showShape={false} />);
    expect(container.querySelector("svg")).toBeNull();
    rerender(<Badge kind="warn" label="Small sample" />);
    expect(container.querySelector('[data-shape="warn"]')).not.toBeNull();
    rerender(<Badge kind="info" label="Template" />);
    expect(container.querySelector('[data-shape="info"]')).not.toBeNull();
  });

  it("D: neutral bands add a leaning chevron", () => {
    const { container } = render(<Badge kind="neutral" label="Neutral, leaning up" lean="up" />);
    expect(container.querySelector('[data-shape="bar"]')).not.toBeNull();
    expect(container.querySelector('[data-shape="chevron-up"]')).not.toBeNull();
  });

  it("L: renders a skeleton pill", () => {
    const { container } = render(<Badge kind="buy" label="Buy" loading />);
    expect(container.querySelector(".skeleton--pill")).not.toBeNull();
    expect(screen.queryByText("Buy")).not.toBeInTheDocument();
  });

  it.each([
    ["Strong Buy", "badge--buy", "up"],
    ["Strong Sell", "badge--sell", "down"],
    ["Neutral, leaning down", "badge--neutral", "chevron-down"],
  ])("BandBadge maps %s", (band, cls, shape) => {
    const { container } = render(<BandBadge band={band} />);
    expect(container.querySelector(".badge")).toHaveClass(cls);
    expect(container.querySelector(`[data-shape="${shape}"]`)).not.toBeNull();
    expect(screen.getByText(band)).toBeInTheDocument();
  });

  it("BandBadge with no band says so in words", () => {
    render(<BandBadge band={null} />);
    expect(screen.getByText("No band")).toBeInTheDocument();
  });
});
