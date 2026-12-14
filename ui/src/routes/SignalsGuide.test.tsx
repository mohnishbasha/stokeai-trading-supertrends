// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { screen, within } from "@testing-library/react";
import { SIGNALS_GUIDE } from "../lib/signals";
import { seriousViolations, THEMES } from "../test/axe";
import { mockApi, renderApp } from "../test/render";

const doc = readFileSync(
  resolve(__dirname, "../../../docs/SIGNALS.md"),
  "utf-8",
);
const plain = (text: string) =>
  text.replace(/\*\*/g, "").replace(/`/g, "").replace(/\s+/g, " ").trim();

function open() {
  mockApi({});
  return renderApp("/guide/signals");
}

describe("Signals guide (TS-UI-969, TS-UI-970, FR-1567, FR-1568, ADR-142)", () => {
  it("is linked from the header as Signals guide (TS-UI-969)", async () => {
    open();
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(
      within(nav).getByRole("link", { name: "Signals guide" }),
    ).toHaveAttribute("href", "/guide/signals");
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "How the Signals tab works",
      }),
    ).toBeInTheDocument();
  });

  it("renders one h2 per widget, with the anchor id the widget links to (TS-UI-970)", async () => {
    open();
    await screen.findByRole("article");
    for (const section of SIGNALS_GUIDE) {
      const heading = screen.getByRole("heading", {
        level: 2,
        name: section.title,
      });
      expect(heading).toHaveAttribute("id", section.id);
    }
  });

  it("matches docs/SIGNALS.md heading for heading and item for item (TS-UI-970)", async () => {
    open();
    const article = plain(
      (await screen.findByRole("article")).textContent ?? "",
    );
    const headings = doc
      .split("\n")
      .filter((l) => l.startsWith("## "))
      .map((l) => plain(l.slice(3)));
    expect(headings).toEqual(SIGNALS_GUIDE.map((s) => s.title));
    const items = doc
      .split("\n")
      .filter((l) => l.startsWith("- "))
      .map((l) => plain(l.slice(2)));
    expect(items.length).toBe(
      SIGNALS_GUIDE.reduce((n, s) => n + s.items.length, 0),
    );
    for (const item of items) expect(article).toContain(item);
  });

  it("carries the disclaimer (TS-UI-970)", async () => {
    open();
    await screen.findByRole("article");
    expect(
      screen.getAllByText(/not investment advice/i).length,
    ).toBeGreaterThan(0);
  });

  it.each(THEMES)(
    "no serious axe violations in the %s theme (TS-UI-970)",
    async (theme) => {
      const { container } = open();
      await screen.findByRole("article");
      expect(await seriousViolations(container, theme)).toEqual([]);
    },
  );
});
