// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { screen } from "@testing-library/react";
import { seriousViolations, THEMES } from "../test/axe";
import { mockApi, renderApp } from "../test/render";

const doc = readFileSync(resolve(__dirname, "../../../docs/RISK_AND_TRADING.md"), "utf-8");
const body = doc.slice(doc.indexOf("## 1."));

const flat = (text: string) => text.replace(/\s+/g, " ").trim();
const plain = (text: string) => flat(text.replace(/\*\*/g, "").replace(/`/g, ""));

/** Every heading, list item, paragraph, and table cell of the doc body, as plain text. */
function docBlocks(): { headings: string[]; texts: string[] } {
  const headings: string[] = [];
  const texts: string[] = [];
  for (const block of body.split(/\n\s*\n/)) {
    const lines = block.trim().split("\n");
    const first = lines[0] ?? "";
    if (first.startsWith("#")) {
      headings.push(plain(first.replace(/^#+\s*/, "")));
    } else if (first.startsWith("|")) {
      for (const row of lines.slice(2)) texts.push(...row.split("|").map(plain).filter((c) => c !== ""));
    } else if (first.startsWith("- ")) {
      texts.push(...block.split(/\n- /).map((item) => plain(item.replace(/^- /, ""))));
    } else {
      texts.push(plain(block));
    }
  }
  return { headings, texts };
}

function open() {
  mockApi({});
  return renderApp("/guide/risk-and-trades");
}

describe("Risk and paper trades guide (TS-UI-931, ADR-136)", () => {
  it("renders under the guide title with the disclaimer", async () => {
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "How risk and paper trades work" })).toBeInTheDocument();
    expect(document.title).toContain("How risk and paper trades work");
    expect(screen.getAllByText(/not investment advice/i).length).toBeGreaterThan(0);
  });

  it("has every heading of docs/RISK_AND_TRADING.md", async () => {
    open();
    await screen.findByRole("heading", { level: 1 });
    const shown = screen.getAllByRole("heading").map((h) => flat(h.textContent ?? ""));
    const { headings } = docBlocks();
    expect(headings.length).toBeGreaterThan(10);
    for (const heading of headings) expect(shown, heading).toContain(heading);
  });

  it("has every sentence and number of the doc body, word for word", async () => {
    open();
    const article = flat((await screen.findByRole("article")).textContent ?? "");
    const { texts } = docBlocks();
    for (const text of texts) expect(article, text).toContain(text);
    for (const number of ["15", "65", "35", "20,000,000", "0.9", "1.5 x ATR14", "1.0 x ATR14", "0.5%", "10% of equity", "15% below", "5 sessions", "50 closed"]) {
      expect(article).toContain(number);
    }
  });
});

describe("Guide accessibility", () => {
  it.each(THEMES)("no serious axe violations in the %s theme", async (theme) => {
    const { container } = open();
    await screen.findByRole("article");
    expect(await seriousViolations(container, theme)).toEqual([]);
  });
});
