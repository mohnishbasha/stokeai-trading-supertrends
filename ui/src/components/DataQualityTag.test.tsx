// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { DataQualityTag, orderFlowLevelFromFlags } from "./DataQualityTag";

describe("DataQualityTag (C-08, TS-UI-046)", () => {
  it("D: daily estimate order flow reads estimated order flow with a triangle", () => {
    const { container } = render(<DataQualityTag kind="order_flow" level="daily_estimate" />);
    expect(screen.getByText("Estimated order flow: daily estimate")).toBeInTheDocument();
    expect(container.querySelector('[data-shape="triangle"]')).not.toBeNull();
    expect(container.querySelector(".dq")).toHaveClass("dq--warn");
  });

  it("D: intraday and trades levels use circle and square shapes", () => {
    const { container, rerender } = render(<DataQualityTag kind="order_flow" level="intraday" />);
    expect(screen.getByText("Estimated order flow: intraday")).toBeInTheDocument();
    expect(container.querySelector('[data-shape="circle"]')).not.toBeNull();
    rerender(<DataQualityTag kind="order_flow" level="trades" />);
    expect(screen.getByText("Estimated order flow: trades")).toBeInTheDocument();
    expect(container.querySelector('[data-shape="square"]')).not.toBeNull();
  });

  it.each([
    ["ok", "Data: ok", "circle"],
    ["degraded", "Data: degraded", "triangle"],
    ["stale", "Data: stale", "triangle"],
    ["insufficient", "Data: insufficient history", "square"],
  ] as const)("D: bars level %s reads %s", (level, text, shape) => {
    const { container } = render(<DataQualityTag kind="bars" level={level} />);
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(container.querySelector(`[data-shape="${shape}"]`)).not.toBeNull();
  });

  it("F: focusable, with its meaning as a described-by tooltip", () => {
    render(<DataQualityTag kind="order_flow" level="daily_estimate" />);
    const tag = screen.getByText("Estimated order flow: daily estimate").closest(".dq");
    expect(tag).toHaveAttribute("tabindex", "0");
    const tip = screen.getByRole("tooltip");
    expect(tag).toHaveAttribute("aria-describedby", tip.id);
    expect(tip).toHaveTextContent(/daily bars/i);
  });

  it("maps the daily_estimate_flow flag to the daily estimate level", () => {
    expect(orderFlowLevelFromFlags(["event_risk", "daily_estimate_flow"])).toBe("daily_estimate");
    expect(orderFlowLevelFromFlags(["event_risk"])).toBeNull();
    expect(orderFlowLevelFromFlags([])).toBeNull();
  });
});
