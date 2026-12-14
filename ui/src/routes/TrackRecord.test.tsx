// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import { seriousViolations, THEMES } from "../test/axe";
import {
  buildBacktestDetail,
  buildBacktestRules,
  buildBacktestList,
  buildTrackRecord,
  buildTrackRecordPick,
  buildTrackRecordStat,
} from "../test/fixtures";
import {
  calls,
  jsonResponse,
  mockApi,
  problemResponse,
  renderApp,
  type Handler,
} from "../test/render";

function open(
  extra: Record<string, Handler | object> = {},
  route = "/track-record",
) {
  const fetchMock = mockApi({
    "GET /api/v1/track-record": buildTrackRecord(),
    "GET /api/v1/backtests": buildBacktestList(),
    "GET /api/v1/backtests/:id": buildBacktestDetail(),
    "GET /api/v1/backtests/:id/rules": buildBacktestRules({ variants: [] }),
    ...extra,
  });
  return { fetchMock, ...renderApp(route) };
}

const table = () =>
  screen.findByRole("table", { name: "Past picks and outcomes" });

describe("Track record screen (US-008)", () => {
  it("TS-UI-024 D: shows tiles per side with the sample size beside every statistic and a small sample label", async () => {
    open();
    const buys = await screen.findByRole("region", {
      name: "Buys at 5 trading days",
    });
    for (const label of [
      "Hit rate",
      "Mean excess",
      "Median excess",
      "Worst pick",
    ]) {
      expect(within(buys).getByText(label)).toBeInTheDocument();
    }
    expect(within(buys).getAllByText("n = 150")).toHaveLength(4);
    expect(within(buys).getByText("54.0%")).toBeInTheDocument();
    expect(within(buys).getByText("+0.4%")).toBeInTheDocument();
    expect(within(buys).getByText("-14.2%")).toBeInTheDocument();
    expect(within(buys).queryByText("Small sample")).not.toBeInTheDocument();
    expect(within(buys).getByRole("link", { name: "ABC" })).toHaveAttribute(
      "href",
      "/ticker/ABC",
    );

    const sells = screen.getByRole("region", {
      name: "Sells at 5 trading days",
    });
    expect(within(sells).getAllByText("n = 12")).toHaveLength(4);
    expect(within(sells).getAllByText("Small sample")).toHaveLength(4);
    expect(
      screen.getByText(/A buy counts as a hit when it beat SPY/),
    ).toBeInTheDocument();
  });

  it("TS-UI-024 E: n = 0 shows n/a, never a percentage", async () => {
    const zero = buildTrackRecordStat({
      side: "buy",
      horizon_days: 5,
      n: 0,
      hit_rate: 0,
      mean_excess_pct: 0,
      median_excess_pct: 0,
      small_sample: true,
      worst: null,
    });
    open({ "GET /api/v1/track-record": buildTrackRecord({ stats: [zero] }) });
    const buys = await screen.findByRole("region", {
      name: "Buys at 5 trading days",
    });
    expect(within(buys).getAllByText("n/a")).toHaveLength(4);
    expect(within(buys).getAllByText("n = 0")).toHaveLength(4);
    expect(buys).not.toHaveTextContent("0.0%");
    // A side with no stat at all reads the same way.
    expect(
      within(
        screen.getByRole("region", { name: "Sells at 5 trading days" }),
      ).getAllByText("n = 0"),
    ).toHaveLength(4);
  });

  it("TS-UI-025 D: losing picks have the same markup and weight as winners, in API order", async () => {
    open();
    const rows = within(await table())
      .getAllByRole("row")
      .slice(1);
    expect(
      rows.map((r) => within(r).getAllByRole("link")[0]?.textContent),
    ).toEqual(["GHI", "ABC", "DEF"]);
    expect(new Set(rows.map((r) => r.className)).size).toBe(1);
    const outcomes = rows.map(
      (r) => r.querySelector(".outcome") as HTMLElement,
    );
    expect(outcomes.map((o) => o.textContent)).toEqual(["Hit", "Miss", "Miss"]);
    expect(new Set(outcomes.map((o) => o.className)).size).toBe(1);
    for (const el of [...rows, ...outcomes]) {
      expect(el.getAttribute("style")).toBeNull();
      expect(el.className).not.toMatch(/muted|dim|loss|miss/);
    }
    // A sell that rose is a miss; shape plus word carry it (no color-only meaning).
    expect(outcomes[2]?.querySelector('[data-shape="cross"]')).not.toBeNull();
    expect(outcomes[0]?.querySelector('[data-shape="check"]')).not.toBeNull();
  });

  it("D: pending horizons say Pending and the outcome column follows the horizon tab", async () => {
    const { user } = open();
    const t = await table();
    expect(within(t).getAllByText("Pending").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("tab", { name: "10 days" }));
    expect(
      await screen.findByRole("columnheader", { name: "Outcome (10d)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Buys at 10 trading days" }),
    ).toBeInTheDocument();
    expect(
      within(await table()).getAllByText("Pending").length,
    ).toBeGreaterThan(3);
  });

  it("D: horizon tabs move with the arrow keys", async () => {
    const { user } = open();
    await table();
    const five = screen.getByRole("tab", { name: "5 days" });
    expect(five).toHaveAttribute("aria-selected", "true");
    five.focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "10 days" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await user.keyboard("{Home}");
    expect(screen.getByRole("tab", { name: "1 day" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("D: shows the band table and one distribution per side with a table for assistive technology", async () => {
    open();
    const bands = await screen.findByRole("table", {
      name: "Statistics by band at 5 trading days",
    });
    expect(within(bands).getAllByRole("row")).toHaveLength(4);
    const dist = screen.getByRole("region", {
      name: "Excess return distribution",
    });
    expect(within(dist).getAllByRole("figure")).toHaveLength(2);
    expect(within(dist).getAllByRole("img")[0]).toHaveAccessibleName(
      /Buys, 5 trading days. n = 23/,
    );
  });

  it("D: filters are sent to the API, written to the URL and reset the page", async () => {
    const { fetchMock, user } = open({}, "/track-record?offset=25");
    await table();
    await user.selectOptions(screen.getByLabelText("Side"), "sell");
    await user.selectOptions(screen.getByLabelText("Band"), "Sell");
    await user.type(screen.getByLabelText("From"), "2026-01-01");
    await user.type(screen.getByLabelText("To"), "2026-02-01");
    await user.selectOptions(
      screen.getByLabelText("Config version"),
      "abc1234567890def".slice(0, 12),
    );
    await waitFor(() => {
      const last = calls(fetchMock)
        .filter(
          ([, path]) => path.includes("band=Sell") && path.includes("config="),
        )
        .pop();
      expect(last?.[1]).toContain("side=sell");
      expect(last?.[1]).toContain("from=2026-01-01");
      expect(last?.[1]).toContain("to=2026-02-01");
      expect(last?.[1]).toContain("config=sha256%3Aabc1234567890def");
      expect(last?.[1]).toContain("offset=0");
    });
    // With a side filter only that side's tiles remain.
    expect(
      screen.queryByRole("region", { name: "Buys at 5 trading days" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Sells at 5 trading days" }),
    ).toBeInTheDocument();
  });

  it("R: a reversed date range is reported inline", async () => {
    open({}, "/track-record?from=2026-03-01&to=2026-02-01");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "start date is after the end date",
    );
  });

  it("D: paging uses limit and offset and keeps the row range visible", async () => {
    const picks = Array.from({ length: 25 }, (_, i) =>
      buildTrackRecordPick({ recommendation_id: `r${i}`, ticker: `T${i}` }),
    );
    const { fetchMock, user } = open({
      "GET /api/v1/track-record": (_req: Request, url: URL) =>
        jsonResponse(
          buildTrackRecord({
            picks: url.searchParams.get("limit") === "500" ? [] : picks,
            picks_total: 60,
            offset: Number(url.searchParams.get("offset") ?? 0),
          }),
        ),
    });
    await table();
    expect(screen.getByText("Rows 1 to 25 of 60")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Previous page" }),
    ).toHaveAttribute("aria-disabled", "true");
    await user.click(screen.getByRole("button", { name: "Next page" }));
    await waitFor(() =>
      expect(
        calls(fetchMock).some(
          ([, p]) => p.includes("offset=25") && p.includes("limit=25"),
        ),
      ).toBe(true),
    );
    expect(await screen.findByText("Rows 26 to 50 of 60")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Previous page" }));
    expect(await screen.findByText("Rows 1 to 25 of 60")).toBeInTheDocument();
  });

  it("D: the worst picks shortcut reorders the page and can be turned off", async () => {
    const { user } = open();
    await table();
    const order = () =>
      within(screen.getByRole("table", { name: "Past picks and outcomes" }))
        .getAllByRole("row")
        .slice(1)
        .map((r) => within(r).getAllByRole("link")[0]?.textContent);
    await user.click(screen.getByRole("button", { name: "Worst picks first" }));
    expect(order()).toEqual(["ABC", "DEF", "GHI"]);
    await user.click(screen.getByRole("button", { name: "Worst picks first" }));
    expect(order()).toEqual(["GHI", "ABC", "DEF"]);
  });

  it("E: no past picks shows the empty state with n = 0 and the disclaimer", async () => {
    open({
      "GET /api/v1/track-record": buildTrackRecord({
        picks: [],
        picks_total: 0,
        stats: [],
        distributions: [],
      }),
    });
    expect(await screen.findByText("No past picks yet")).toBeInTheDocument();
    expect(screen.getByText(/n = 0/)).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Disclaimer" }),
    ).toHaveTextContent("not investment advice");
  });

  it("E: no match under filters offers to clear them", async () => {
    const { user } = open(
      {
        "GET /api/v1/track-record": buildTrackRecord({
          picks: [],
          picks_total: 0,
        }),
      },
      "/track-record?side=buy",
    );
    expect(
      await screen.findByText("No picks match these filters"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByLabelText("Side")).toHaveValue("");
  });

  it("X: a failed load shows an error and keeps the disclaimer", async () => {
    open({
      "GET /api/v1/track-record": () => problemResponse({ detail: "boom" }),
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not load the track record",
    );
    expect(
      screen.getByRole("region", { name: "Disclaimer" }),
    ).toBeInTheDocument();
  });

  it("L: shows a loading skeleton first", () => {
    const { container } = open();
    expect(
      container.querySelector(".skeleton[aria-busy='true']"),
    ).not.toBeNull();
  });

  it("D: the full disclaimer is shown on the picks tab", async () => {
    open();
    await table();
    expect(
      screen.getByRole("region", { name: "Disclaimer" }),
    ).toHaveTextContent(
      "Past and backtested performance does not predict future results",
    );
  });
});

describe("Backtest tab (TS-UI-026)", () => {
  it("D: is separate and labels every figure hypothetical", async () => {
    const { user } = open();
    await table();
    await user.click(
      screen.getByRole("tab", { name: "Backtest (hypothetical)" }),
    );
    const panel = await screen.findByRole("region", {
      name: "Backtest (hypothetical)",
    });
    expect(
      await within(panel).findByRole("region", {
        name: /Buys at 5 trading days/,
      }),
    ).toBeInTheDocument();
    // No real picks table on this tab.
    expect(
      screen.queryByRole("table", { name: "Past picks and outcomes" }),
    ).not.toBeInTheDocument();
    expect(
      within(panel).getAllByText(/^Hypothetical: backtested, not real trading/)
        .length,
    ).toBeGreaterThanOrEqual(3);
    const tiles = panel.querySelectorAll(".stat-tile");
    expect(tiles.length).toBe(8);
    for (const tile of tiles) expect(tile).toHaveTextContent(/hypothetical/i);
    for (const figure of panel.querySelectorAll("figure"))
      expect(figure.closest(".backtest-figure")).toHaveTextContent(
        /hypothetical/i,
      );
    for (const t of within(panel).getAllByRole("table"))
      expect(t).toHaveTextContent(/hypothetical/i);
    expect(
      screen.getByRole("region", { name: "Disclaimer" }),
    ).toBeInTheDocument();
  });

  it("D: reads only the backtest endpoints and lets the user pick a backtest", async () => {
    const list = buildBacktestList();
    const first = list.items[0] as (typeof list.items)[number];
    const { fetchMock, user } = open(
      {
        "GET /api/v1/backtests": {
          ...list,
          items: [first, { ...first, id: "01BACKTEST0000000000000002" }],
        },
      },
      "/track-record?tab=backtest",
    );
    const panel = await screen.findByRole("region", {
      name: "Backtest (hypothetical)",
    });
    await within(panel).findByRole("region", {
      name: /Buys at 5 trading days/,
    });
    await user.selectOptions(
      within(panel).getByLabelText("Backtest"),
      "01BACKTEST0000000000000002",
    );
    await waitFor(() =>
      expect(
        calls(fetchMock).some(
          ([, p]) => p === "/api/v1/backtests/01BACKTEST0000000000000002",
        ),
      ).toBe(true),
    );
    expect(
      calls(fetchMock).some(([, p]) => p.startsWith("/api/v1/track-record")),
    ).toBe(false);
  });

  it("H: shows the entry and exit rules comparison when the backtest has one (TS-BKT-998)", async () => {
    open(
      { "GET /api/v1/backtests/:id/rules": buildBacktestRules() },
      "/track-record?tab=backtest",
    );
    const panel = await screen.findByRole("region", {
      name: "Backtest (hypothetical)",
    });
    const rules = await within(panel).findByRole("table", {
      name: "Entry and exit rules (hypothetical)",
    });
    expect(rules).toHaveTextContent("E0X0");
    expect(rules.closest(".backtest-figure")).toHaveTextContent(
      /Hypothetical: backtested, not real trading/,
    );
  });

  it("X: a failed rules comparison load leaves the rest of the backtest in place", async () => {
    open(
      {
        "GET /api/v1/backtests/:id/rules": () =>
          problemResponse({ detail: "boom" }),
      },
      "/track-record?tab=backtest",
    );
    const panel = await screen.findByRole("region", {
      name: "Backtest (hypothetical)",
    });
    expect(
      await within(panel).findByRole("region", {
        name: /Buys at 5 trading days/,
      }),
    ).toBeInTheDocument();
    expect(
      within(panel).queryByRole("table", {
        name: "Entry and exit rules (hypothetical)",
      }),
    ).not.toBeInTheDocument();
  });

  it("E: no backtests still shows the hypothetical label", async () => {
    open(
      { "GET /api/v1/backtests": buildBacktestList({ items: [] }) },
      "/track-record?tab=backtest",
    );
    expect(await screen.findByText("No backtests yet")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(
      "Hypothetical: backtested, not real trading",
    );
  });

  it("X: a failed list load shows an error", async () => {
    open(
      { "GET /api/v1/backtests": () => problemResponse({ detail: "boom" }) },
      "/track-record?tab=backtest",
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not load the backtests",
    );
  });

  it("X: a failed detail load shows an error", async () => {
    open(
      {
        "GET /api/v1/backtests/:id": () => problemResponse({ detail: "boom" }),
      },
      "/track-record?tab=backtest",
    );
    expect(
      await screen.findByText("Could not load the backtest"),
    ).toBeInTheDocument();
  });

  it("E: a backtest without stats or equity points still labels itself hypothetical", async () => {
    open(
      {
        "GET /api/v1/backtests/:id": buildBacktestDetail({
          stats: [],
          equity_curve: [],
        }),
      },
      "/track-record?tab=backtest",
    );
    const panel = await screen.findByRole("region", {
      name: "Backtest (hypothetical)",
    });
    expect(
      await within(panel).findByText(/No equity curve was stored/),
    ).toBeInTheDocument();
    for (const tile of panel.querySelectorAll(".stat-tile"))
      expect(tile).toHaveTextContent(/hypothetical/i);
  });
});

describe("accessibility", () => {
  it.each(THEMES)(
    "A: no serious axe violations in the %s theme",
    async (theme) => {
      const { container } = open();
      await table();
      expect(await seriousViolations(container, theme)).toEqual([]);
    },
  );
});
