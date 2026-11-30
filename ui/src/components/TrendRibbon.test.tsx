// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TrendRibbon } from "./TrendRibbon";

describe("TrendRibbon (C-05, TS-UI-001, TS-A11Y-005 text alternative)", () => {
  it("D: role img with the generated label; accepts the 10-character API ribbon", () => {
    render(<TrendRibbon ribbon="DDDDDDDUUU" barsSinceFlip={3} />);
    expect(
      screen.getByRole("img", { name: "Up 3 sessions, flipped 3 sessions ago" }),
    ).toBeInTheDocument();
  });

  it("D: draws 60 cells by default, pads missing history on the left as empty", () => {
    const { container } = render(<TrendRibbon ribbon="DDDDDDDUUU" barsSinceFlip={3} />);
    expect(container.querySelectorAll(".ribbon__cell")).toHaveLength(60);
    expect(container.querySelectorAll(".ribbon__cell--empty")).toHaveLength(50);
    expect(container.querySelectorAll(".ribbon__cell--up")).toHaveLength(3);
    expect(container.querySelectorAll(".ribbon__cell--down")).toHaveLength(7);
  });

  it("D: up cells are full height and down cells half height (not color only)", () => {
    const { container } = render(<TrendRibbon ribbon="UD" sessions={2} />);
    const up = container.querySelector(".ribbon__cell--up");
    const down = container.querySelector(".ribbon__cell--down");
    expect(up).toHaveAttribute("height", "6");
    expect(down).toHaveAttribute("height", "3");
  });

  it("D: marks each flip with a tick and outlines the most recent cell", () => {
    const { container } = render(<TrendRibbon ribbon="UUDDUU" sessions={6} />);
    expect(container.querySelectorAll(".ribbon__flip")).toHaveLength(2);
    expect(container.querySelectorAll(".ribbon__today")).toHaveLength(1);
  });

  it("D: a ribbon longer than the window keeps the most recent sessions", () => {
    const { container } = render(<TrendRibbon ribbon={"D".repeat(5) + "U".repeat(60)} />);
    expect(container.querySelectorAll(".ribbon__cell")).toHaveLength(60);
    expect(container.querySelectorAll(".ribbon__cell--up")).toHaveLength(60);
  });

  it("F: focusable; arrow keys move a cell cursor announced politely", async () => {
    render(
      <TrendRibbon
        ribbon="UUD"
        sessions={3}
        dates={["2026-11-03", "2026-11-04", "2026-11-05"]}
      />,
    );
    const ribbon = screen.getByRole("img");
    await userEvent.tab();
    expect(ribbon).toHaveFocus();
    const live = screen.getByTestId("ribbon-live");
    expect(live).toHaveAttribute("aria-live", "polite");
    expect(live).toHaveTextContent("2026-11-05, Supertrend down");
    await userEvent.keyboard("{ArrowLeft}");
    expect(live).toHaveTextContent("2026-11-04, Supertrend up");
    await userEvent.keyboard("{ArrowLeft}{ArrowLeft}{ArrowLeft}");
    expect(live).toHaveTextContent("2026-11-03, Supertrend up");
    await userEvent.keyboard("{End}");
    expect(live).toHaveTextContent("2026-11-05, Supertrend down");
    await userEvent.keyboard("{Home}");
    expect(live).toHaveTextContent("2026-11-03, Supertrend up");
    await userEvent.keyboard("{ArrowRight}");
    expect(live).toHaveTextContent("2026-11-04, Supertrend up");
    await userEvent.keyboard("{Escape}");
    expect(live).toHaveTextContent("");
  });

  it("H: pointer hover and tap show the cell text beneath the ribbon", () => {
    render(<TrendRibbon ribbon="UUDD" sessions={4} />);
    const ribbon = screen.getByRole("img");
    ribbon.getBoundingClientRect = () =>
      ({ left: 0, width: 400, top: 0, height: 10, right: 400, bottom: 10, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;
    fireEvent.mouseMove(ribbon, { clientX: 50 });
    const live = screen.getByTestId("ribbon-live");
    expect(live).toHaveTextContent("3 sessions ago, Supertrend up");
    fireEvent.click(ribbon, { clientX: 390 });
    expect(live).toHaveTextContent("Latest session, Supertrend down");
    fireEvent.mouseLeave(ribbon);
    expect(live).toHaveTextContent("");
  });

  it("H: hovering a padded empty cell reports no data", () => {
    render(<TrendRibbon ribbon="U" sessions={4} />);
    const ribbon = screen.getByRole("img");
    ribbon.getBoundingClientRect = () =>
      ({ left: 0, width: 400, top: 0, height: 10, right: 400, bottom: 10, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;
    fireEvent.mouseMove(ribbon, { clientX: 10 });
    expect(screen.getByTestId("ribbon-live")).toHaveTextContent("No session data");
  });

  it("E: an empty string shows a bg-3 strip and the words No trend history", () => {
    const { container } = render(<TrendRibbon ribbon="" />);
    expect(screen.getByRole("img", { name: "No trend history" })).toBeInTheDocument();
    expect(screen.getByText("No trend history")).toBeVisible();
    expect(container.querySelector(".ribbon__empty-strip")).not.toBeNull();
  });

  it("L: a 6 px skeleton strip", () => {
    const { container } = render(<TrendRibbon ribbon="UUU" loading />);
    expect(container.querySelector(".skeleton--ribbon")).not.toBeNull();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });
});
