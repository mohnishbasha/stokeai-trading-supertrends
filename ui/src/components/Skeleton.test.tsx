// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { act, render, screen } from "@testing-library/react";
import { Skeleton } from "./Skeleton";

describe("Skeleton (C-12, TS-UI-001)", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it.each(["line", "block", "pill", "dial", "ribbon", "table-row"] as const)(
    "L: shape %s renders the shape class and aria-busy",
    (shape) => {
      const { container } = render(<Skeleton shape={shape} />);
      const node = container.querySelector(".skeleton");
      expect(node).toHaveClass(`skeleton--${shape}`);
      expect(node).toHaveAttribute("aria-busy", "true");
    },
  );

  it("L: width and height become inline sizes", () => {
    const { container } = render(<Skeleton shape="block" width="40%" height={120} />);
    expect(container.querySelector(".skeleton")).toHaveStyle({ width: "40%", height: "120px" });
  });

  it("L: a Loading label is announced only after 400 ms", () => {
    vi.useFakeTimers();
    render(<Skeleton shape="line" label="Loading picks" />);
    expect(screen.queryByText("Loading picks")).not.toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(400);
    });
    expect(screen.getByText("Loading picks")).toHaveClass("sr-only");
  });

  it("L: the default label is Loading", () => {
    vi.useFakeTimers();
    render(<Skeleton shape="line" />);
    act(() => {
      vi.advanceTimersByTime(401);
    });
    expect(screen.getByText("Loading")).toBeInTheDocument();
  });
});
