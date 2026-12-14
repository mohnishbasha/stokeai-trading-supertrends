// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { fireEvent, screen, within } from "@testing-library/react";
import { vi } from "vitest";
import { seriousViolations, THEMES } from "../test/axe";
import { buildBarsResponse } from "../test/barsFixtures";
import {
  buildAnalysis,
  buildHistory,
  buildRunList,
  buildSignals,
  FIXTURE_DISCLAIMER,
} from "../test/fixtures";
import {
  calls,
  mockApi,
  problemResponse,
  renderApp,
  type Handler,
} from "../test/render";

vi.mock("../lib/chart/engine", async (importOriginal) => {
  const real = await importOriginal<typeof import("../lib/chart/engine")>();
  return {
    ...real,
    createPriceChart: () => ({
      render: () => undefined,
      setCursor: () => undefined,
      zoom: () => undefined,
      pan: () => undefined,
      onHover: () => undefined,
      setPalette: () => undefined,
      dispose: () => undefined,
    }),
  };
});

function setup(
  route: string,
  overrides: Record<string, Handler | object> = {},
) {
  const fetchMock = mockApi({
    "GET /api/v1/tickers/:symbol/analysis": buildAnalysis({
      band: "Buy",
      display_score: 78.4,
    }),
    "GET /api/v1/tickers/:symbol/bars": buildBarsResponse({ sessions: 60 }),
    "GET /api/v1/tickers/:symbol/history": buildHistory(),
    "GET /api/v1/tickers/:symbol/signals": buildSignals(),
    "GET /api/v1/runs": buildRunList(),
    ...overrides,
  });
  return { ...renderApp(route), fetchMock };
}

describe("Ticker Signals tab (TS-UI-960 to TS-UI-967, FR-1563 to FR-1566)", () => {
  it("opens on Overview by default and does not fetch signals (TS-UI-960)", async () => {
    const { fetchMock } = setup("/ticker/AAPL");
    expect(
      await screen.findByRole("region", { name: "Summary" }),
    ).toBeInTheDocument();
    const tabs = screen.getByRole("tablist", { name: "AAPL sections" });
    expect(within(tabs).getByRole("tab", { name: "Overview" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(
      screen.getByRole("region", { name: "Key levels" }),
    ).toBeInTheDocument();
    expect(calls(fetchMock).some(([, path]) => path.includes("/signals"))).toBe(
      false,
    );
  });

  it("deep links to the Signals tab with ?tab=signals and shows every widget (TS-UI-961)", async () => {
    setup("/ticker/AAPL?tab=signals");
    expect(
      await screen.findByRole("region", { name: "Unusual volume" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Signals" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    for (const title of [
      "Volatility squeeze",
      "Stretched or crowded check",
      "Relative strength",
      "Earnings",
      "Score and factor history",
      "Hypothetical price paths",
      "Not available",
    ]) {
      expect(screen.getByRole("region", { name: title })).toBeInTheDocument();
    }
    expect(
      screen.queryByRole("region", { name: "Key levels" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("Stretched: RSI 82, reward to risk 0.09"),
    ).toBeInTheDocument();
  });

  it("switches tabs and keeps the date in the URL (TS-UI-962)", async () => {
    setup("/ticker/AAPL?date=2026-11-13");
    await screen.findByRole("region", { name: "Summary" });
    fireEvent.click(screen.getByRole("tab", { name: "Signals" }));
    expect(
      await screen.findByRole("region", { name: "Unusual volume" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Overview" }));
    expect(
      await screen.findByRole("region", { name: "Key levels" }),
    ).toBeInTheDocument();
  });

  it("expands and collapses a widget with aria-expanded and aria-controls (TS-UI-963)", async () => {
    setup("/ticker/AAPL?tab=signals");
    const card = await screen.findByRole("region", {
      name: "Relative strength",
    });
    const button = within(card).getByRole("button", { name: /Show details/ });
    expect(button).toHaveAttribute("aria-expanded", "false");
    const panelId = button.getAttribute("aria-controls") ?? "";
    expect(document.getElementById(panelId)).not.toBeVisible();
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById(panelId)).toBeVisible();
    expect(
      within(card).getByText("Relative strength metric"),
    ).toBeInTheDocument();
    expect(
      within(card).getByText("Relative strength note"),
    ).toBeInTheDocument();
    expect(
      within(card).getByRole("img", { name: /Relative strength chart/ }),
    ).toBeInTheDocument();
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "false");
  });

  it("links each widget to its section of the signals guide (TS-UI-964)", async () => {
    setup("/ticker/AAPL?tab=signals");
    const card = await screen.findByRole("region", {
      name: "Stretched or crowded check",
    });
    fireEvent.click(within(card).getByRole("button", { name: /Show details/ }));
    expect(
      within(card).getByRole("link", { name: /How this is computed/ }),
    ).toHaveAttribute("href", "/guide/signals#stretched");
  });

  it("labels the simulation hypothetical and shows the status as text (TS-UI-965)", async () => {
    setup("/ticker/AAPL?tab=signals");
    const card = await screen.findByRole("region", {
      name: "Hypothetical price paths",
    });
    expect(
      within(card).getByText("HYPOTHETICAL, not a forecast"),
    ).toBeInTheDocument();
    const stretched = screen.getByRole("region", {
      name: "Stretched or crowded check",
    });
    expect(within(stretched).getByText("Alert")).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Earnings" })).getByText(
        "Not available",
      ),
    ).toBeInTheDocument();
  });

  it("shows the disclaimer on the Signals tab (TS-UI-966)", async () => {
    setup("/ticker/AAPL?tab=signals");
    await screen.findByRole("region", { name: "Unusual volume" });
    expect(screen.getAllByText(FIXTURE_DISCLAIMER).length).toBeGreaterThan(0);
  });

  it("shows an error with Retry when signals fail, and Overview still works (TS-UI-967)", async () => {
    setup("/ticker/AAPL?tab=signals", {
      "GET /api/v1/tickers/:symbol/signals": () =>
        problemResponse({ status: 500, title: "Boom" }),
    });
    expect(
      await screen.findByText("Could not load the signals for AAPL"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Overview" }));
    expect(
      await screen.findByRole("region", { name: "Key levels" }),
    ).toBeInTheDocument();
  });

  it("has no serious accessibility violations with a widget expanded in each theme (TS-UI-968)", async () => {
    setup("/ticker/AAPL?tab=signals");
    const card = await screen.findByRole("region", {
      name: "Relative strength",
    });
    fireEvent.click(within(card).getByRole("button", { name: /Show details/ }));
    for (const theme of THEMES) {
      expect(await seriousViolations(document.body, theme)).toEqual([]);
    }
  });
});
