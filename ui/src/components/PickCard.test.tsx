// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, within } from "@testing-library/react";
import { buildAnalysis, buildPick } from "../test/fixtures";
import { mockApi, renderWithProviders } from "../test/render";
import { GroupFilter } from "./GroupFilter";
import { NearestMissLine } from "./NearestMissLine";
import { PickCard } from "./PickCard";

const rich = buildPick({
  ticker: "ORCL",
  band: "Strong Buy",
  display_score: 84,
  confidence: 71,
  days_on_list: 4,
  flags: ["event_risk", "estimated_order_flow", "low_liquidity"],
  regime: "trending",
  top_factors: [
    { id: "supertrend", contribution: 23.4 },
    { id: "macd", contribution: 9.1 },
    { id: "sma", contribution: 4 },
    { id: "volatility", contribution: -5 },
  ],
  narrative: { text: "ORCL trades above its Supertrend line.", source: "template", model: null },
  invalidation: { level: 212.4, rule: "daily close below the Supertrend line" },
  expected_1d_move: 4.1,
  levels: { next_target: 236, resistance: [229.5, 236], support: [215.1, 208.7], cloud_34_50: [206.3, 210.8], fib: { "0.618": 220.5 } },
  supertrend: { dir_d: 1, dir_w: -1, bars_since_flip: 3, line: 212.4, distance_atr: 1 },
});

function renderCard(pick = rich, groups: string[] = ["semis", "fab-7"], name: string | null = "Oracle Corp") {
  mockApi({});
  return renderWithProviders(
    <ul>
      <PickCard pick={pick} name={name} groups={groups} date="2026-11-13" />
    </ul>,
  );
}

describe("PickCard (TS-UI-009, 010, 012, 023)", () => {
  it("TS-A11Y-006 the dial announces a snake_case API band as words, not as an identifier", () => {
    renderCard({ ...rich, band: "strong_sell", side: "sell" });
    expect(screen.getByRole("img", { name: /out of 100, band Strong Sell$/ })).toBeInTheDocument();
  });

  it("shows header, score, confidence, side word and glyph", () => {
    renderCard();
    expect(screen.getByRole("link", { name: "ORCL" })).toHaveAttribute("href", "/ticker/ORCL");
    expect(screen.getByText("Oracle Corp")).toBeInTheDocument();
    expect(document.querySelector(".badge--buy")).toHaveTextContent("Strong Buy");
    expect(screen.getByText("84.0")).toBeInTheDocument();
    expect(screen.getByText("Confidence 71 of 100")).toBeInTheDocument();
    expect(document.querySelector('[data-shape="up"]')).not.toBeNull();
  });

  it("shows the company name from the pick, the earnings date and the event risk badge (GD-024)", () => {
    renderCard(buildPick({ name: "Oracle Corporation", event_risk: true, earnings_date: "2026-12-03", days_to_earnings: 2, flags: [] }), [], null);
    expect(screen.getByText("Oracle Corporation")).toBeInTheDocument();
    expect(screen.getByText("Earnings 2026-12-03 (2 sessions)")).toBeInTheDocument();
    expect(screen.getByText(/Event risk/)).toBeInTheDocument();
  });

  it("uses the down shape and the word Sell for a sell pick", () => {
    renderCard(buildPick({ side: "sell", band: "Sell", ticker: "ZZZ", display_score: 22 }));
    const badge = document.querySelector(".badge--sell");
    expect(badge).toHaveTextContent("Sell");
    expect(badge?.querySelector('[data-shape="down"]')).not.toBeNull();
    expect(badge?.querySelector('[data-shape="up"]')).toBeNull();
  });

  it("shows the ribbon caption, flip distance and days on the list", () => {
    renderCard();
    expect(screen.getByText("Supertrend up (daily), down (weekly), flipped 3 bars ago")).toBeInTheDocument();
    expect(screen.getByText("Day 4 on the list")).toBeInTheDocument();
  });

  it("omits the day line when days_on_list is missing", () => {
    renderCard(buildPick({ days_on_list: null }));
    expect(screen.queryByText(/on the list/)).not.toBeInTheDocument();
  });

  it("shows the top factors with the opposing one, the narrative and its source", () => {
    renderCard();
    const factors = screen.getAllByRole("listitem").filter((li) => li.hasAttribute("data-factor"));
    expect(factors.map((li) => li.getAttribute("data-factor"))).toEqual(["supertrend", "macd", "volatility"]);
    expect(screen.getByText("ORCL trades above its Supertrend line.")).toBeInTheDocument();
    expect(screen.getByText(/Template text/)).toBeInTheDocument();
  });

  it("says so when no narrative is stored", () => {
    renderCard(buildPick({ narrative: null }));
    expect(screen.getByText("No narrative stored for this pick")).toBeInTheDocument();
  });

  it("shows invalidation first, the expected move and key levels", () => {
    renderCard();
    expect(screen.getByText(/212\.40: daily close below the Supertrend line/)).toBeInTheDocument();
    expect(screen.getByText(/plus or minus 4\.10/)).toBeInTheDocument();
    expect(screen.getByText("236.00")).toBeInTheDocument();
  });

  it("shows event risk, estimated order flow, regime, other flags and group chips", () => {
    renderCard();
    expect(screen.getByText(/Event risk/)).toBeInTheDocument();
    expect(screen.getByText("Estimated order flow: daily estimate")).toBeInTheDocument();
    expect(screen.getByText("Trending")).toBeInTheDocument();
    expect(screen.getByText("low liquidity")).toBeInTheDocument();
    expect(screen.getByText("semis")).toBeInTheDocument();
    expect(screen.getByText("fab-7")).toBeInTheDocument();
  });

  it("shows no flags row content for a clean pick", () => {
    renderCard(buildPick({ flags: [], regime: null }), []);
    expect(screen.queryByText(/Event risk/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Estimated order flow/)).not.toBeInTheDocument();
  });

  it("links Details to the ticker screen with the date", () => {
    renderCard();
    expect(screen.getByRole("link", { name: "Details for ORCL" })).toHaveAttribute("href", "/ticker/ORCL?date=2026-11-13");
  });

  it("expands all factors in place from the analysis endpoint", async () => {
    const fetchMock = mockApi({
      "GET /api/v1/tickers/:symbol/analysis": buildAnalysis({
        ticker: "ORCL",
        factors: [
          { id: "supertrend", score: 80, weight: 20, base_weight: 20, contribution: 23.4, quality: "ok", reasons: ["Up"] },
          { id: "rsi_like", score: 10, weight: 5, base_weight: 5, contribution: -1, quality: "ok", reasons: [] },
        ],
      }),
    });
    const { user } = renderWithProviders(
      <ul>
        <PickCard pick={rich} name={null} groups={[]} date="2026-11-13" />
      </ul>,
    );
    expect(fetchMock).not.toHaveBeenCalled();
    const button = screen.getByRole("button", { name: "Show all 12 factors" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    await user.click(button);
    expect(screen.getByRole("button", { name: "Hide all factors" })).toHaveAttribute("aria-expanded", "true");
    const all = await screen.findByRole("list", { name: "All factors for ORCL" });
    expect(within(all).getAllByRole("listitem")).toHaveLength(2);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("shows an inline error when the full factor list fails to load", async () => {
    mockApi({});
    const { user } = renderWithProviders(
      <ul>
        <PickCard pick={rich} name={null} groups={[]} date="2026-11-13" />
      </ul>,
    );
    await user.click(screen.getByRole("button", { name: "Show all 12 factors" }));
    expect(await screen.findByText("Could not load all factors.")).toBeInTheDocument();
  });
});

describe("NearestMissLine (C-22)", () => {
  it("states a partial side and the nearest candidate", () => {
    renderWithProviders(
      <NearestMissLine side="buy" count={1} max={3} nearest={{ ticker: "XYZ", display_score: 61.2, reason: "score below the buy threshold of 65" }} />,
    );
    expect(screen.getByText("No more qualifying buys today. Showing 1 of 3.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "XYZ" })).toHaveAttribute("href", "/ticker/XYZ");
    expect(screen.getByText(/score 61\.2\. Reason: score below the buy threshold of 65/)).toBeInTheDocument();
  });

  it("states an empty side", () => {
    renderWithProviders(<NearestMissLine side="sell" count={0} max={2} nearest={null} />);
    expect(screen.getByText("No qualifying sells today.")).toBeInTheDocument();
    expect(screen.getByText(/No candidate came close/)).toBeInTheDocument();
  });

  it("renders nothing when the side is full", () => {
    const { container } = renderWithProviders(<NearestMissLine side="buy" count={3} max={3} nearest={null} />);
    expect(container.querySelector(".nearest-miss")).toBeNull();
  });
});

describe("GroupFilter (C-24)", () => {
  it("lists All plus the groups and reports changes", async () => {
    const onChange = vi.fn();
    const { user } = renderWithProviders(
      <GroupFilter groups={[{ slug: "semis", name: "Semis" }]} selected={null} onChange={onChange} />,
    );
    const select = screen.getByRole("combobox", { name: "Group" });
    expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["All", "Semis"]);
    await user.selectOptions(select, "semis");
    expect(onChange).toHaveBeenCalledWith("semis");
    await user.selectOptions(select, "All");
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it("points to the Watchlist when there are no groups", () => {
    renderWithProviders(<GroupFilter groups={[]} selected={null} onChange={() => undefined} />);
    expect(screen.getByText("No groups yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add a group on the Watchlist screen." })).toHaveAttribute("href", "/watchlist");
  });
});
