// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, within } from "@testing-library/react";
import { buildAnalysis, buildPick } from "../test/fixtures";
import { mockApi, renderWithProviders } from "../test/render";
import { GroupChips } from "./GroupChips";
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

function renderCard(pick = rich, groups: string[] = ["Semis & Datacenters", "Mega-cap & AI"], name: string | null = "Oracle Corp") {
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

  it("TS-UI-914 shows the key-levels strip: invalidation with its rule, next target and the ATR move", () => {
    renderCard();
    const strip = screen.getByLabelText("Key levels for ORCL");
    const terms = within(strip).getAllByRole("term").map((t) => t.textContent);
    expect(terms).toEqual(["Invalidation", "Next target", "Expected 1-day move*"]);
    expect(within(strip).getByText("212.40")).toBeInTheDocument();
    expect(within(strip).getByText("daily close below the Supertrend line")).toBeInTheDocument();
    expect(within(strip).getByText("236.00")).toBeInTheDocument();
    expect(within(strip).getByText("\u00b14.10")).toHaveAttribute("aria-hidden", "true");
    expect(within(strip).getByText("plus or minus 4.10")).toHaveClass("sr-only");
    expect(screen.getByText(/14-day ATR, an estimate from recent volatility, not a forecast/)).toBeInTheDocument();
  });

  it("TS-UI-915 keeps resistance, support, Fib and the 34/50 cloud in a collapsed All levels disclosure", async () => {
    const { user } = renderCard();
    const toggle = screen.getByRole("button", { name: "All levels for ORCL" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Resistance")).not.toBeInTheDocument();
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const panel = document.getElementById(toggle.getAttribute("aria-controls") ?? "") as HTMLElement;
    expect(within(panel).getByText("Resistance")).toBeInTheDocument();
    expect(within(panel).getByText("229.50, 236.00")).toBeInTheDocument();
    expect(within(panel).getByText("215.10, 208.70")).toBeInTheDocument();
    expect(within(panel).getByText("206.30 to 210.80")).toBeInTheDocument();
    expect(within(panel).getByText("220.50")).toBeInTheDocument();
    expect(within(panel).queryByText("Invalidation")).not.toBeInTheDocument();
  });

  it("TS-UI-916 hides the All levels toggle when no extra level is stored", () => {
    renderCard(buildPick({ levels: { next_target: 120 } }));
    expect(screen.queryByRole("button", { name: /^All levels/ })).not.toBeInTheDocument();
    expect(screen.getByText("120.00")).toBeInTheDocument();
  });

  it("TS-UI-917 clamps a long narrative to three lines with a Read more toggle", async () => {
    const long = "ORCL trades above its Supertrend line. ".repeat(8).trim();
    const { user } = renderCard({ ...rich, narrative: { text: long, source: "template", model: null } });
    const text = screen.getByText(long);
    expect(text).toHaveClass("narrative__text--clamped");
    const more = screen.getByRole("button", { name: "Read more of the ORCL narrative" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    await user.click(more);
    expect(text).not.toHaveClass("narrative__text--clamped");
    expect(screen.getByRole("button", { name: "Show less of the ORCL narrative" })).toHaveAttribute("aria-expanded", "true");
  });

  it("TS-UI-918 shows no Read more toggle for a short narrative", () => {
    renderCard();
    expect(screen.queryByRole("button", { name: /Read more/ })).not.toBeInTheDocument();
    expect(screen.getByText("ORCL trades above its Supertrend line.")).not.toHaveClass("narrative__text--clamped");
  });

  it("shows event risk, estimated order flow, regime, other flags and group chips", () => {
    renderCard();
    expect(screen.getByText(/Event risk/)).toBeInTheDocument();
    expect(screen.getByText("Estimated order flow: daily estimate")).toBeInTheDocument();
    expect(screen.getByText("Trending")).toBeInTheDocument();
    expect(screen.getByText("low liquidity")).toBeInTheDocument();
    expect(screen.getByText("Semis & Datacenters")).toBeInTheDocument();
    expect(screen.getByText("Mega-cap & AI")).toBeInTheDocument();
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

describe("GroupChips (C-24)", () => {
  const groups = [
    { slug: "semis-datacenters", name: "Semis & Datacenters", count: 18 },
    { slug: "healthcare", name: "Healthcare", count: 14 },
    { slug: "empty", name: "Empty list", count: 0 },
  ];

  it("TS-UI-919 shows All with the total, one chip per non-empty list with its count, and reports changes", async () => {
    const onChange = vi.fn();
    const { user } = renderWithProviders(<GroupChips label="Filter by watchlist" groups={groups} total={189} selected={null} onChange={onChange} />);
    const set = screen.getByRole("group", { name: "Filter by watchlist" });
    const chips = within(set).getAllByRole("button");
    expect(chips.map((c) => c.textContent)).toEqual(["All (189)", "Semis & Datacenters (18)", "Healthcare (14)"]);
    expect(chips[0]).toHaveAttribute("aria-pressed", "true");
    expect(chips[1]).toHaveAttribute("aria-pressed", "false");
    await user.click(chips[1] as HTMLElement);
    expect(onChange).toHaveBeenCalledWith("semis-datacenters");
    await user.click(chips[0] as HTMLElement);
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it("marks the selected list as pressed", () => {
    renderWithProviders(<GroupChips label="Filter" groups={groups} total={189} selected="healthcare" onChange={() => undefined} />);
    expect(screen.getByRole("button", { name: "Healthcare (14)" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "All (189)" })).toHaveAttribute("aria-pressed", "false");
  });

  it("shows the empty hint when no list has a ticker", () => {
    renderWithProviders(
      <GroupChips label="Filter" groups={[]} total={0} selected={null} onChange={() => undefined} emptyHint={<p>No watchlists yet.</p>} />,
    );
    expect(screen.getByText("No watchlists yet.")).toBeInTheDocument();
    expect(screen.queryByRole("group")).not.toBeInTheDocument();
  });
});
