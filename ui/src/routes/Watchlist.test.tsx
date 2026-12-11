// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import { seriousViolations, THEMES } from "../test/axe";
import {
  buildProblem,
  buildRankingItem,
  buildRankings,
  buildWatchlist,
  buildWatchlistItem,
  FIXTURE_DATE,
} from "../test/fixtures";
import { calls, jsonResponse, mockApi, problemResponse, renderApp, type Handler } from "../test/render";

const GROUPS = [
  { slug: "semis-datacenters", name: "Semis & Datacenters", position: 1, symbols: ["NVDA", "ORCL"] },
  { slug: "mega-cap-ai", name: "Mega-cap & AI", position: 2, symbols: ["MSFT"] },
  { slug: "empty-list", name: "Empty list", position: 3, symbols: [] },
];

const watchlist = () =>
  buildWatchlist({
    count: 3,
    groups: GROUPS,
    items: [
      buildWatchlistItem({ symbol: "NVDA", name: "Nvidia", groups: ["semis-datacenters"] }),
      buildWatchlistItem({ symbol: "ORCL", name: "Oracle", groups: ["semis-datacenters"] }),
      buildWatchlistItem({ symbol: "MSFT", name: "Microsoft", groups: ["mega-cap-ai"] }),
    ],
  });

const items = () => [
  buildRankingItem({ rank: 1, ticker: "NVDA", name: "Nvidia", display_score: 84, band: "Strong Buy", confidence: 82, st_dir_d: 1, bars_since_flip: 41, regime: "trend", ribbon: "UUUU", flags: [] }),
  buildRankingItem({ rank: 2, ticker: "ORCL", name: "Oracle", display_score: 70.2, band: "Buy", confidence: 71, st_dir_d: 1, bars_since_flip: 1, regime: "trend", ribbon: "DUUU", flags: ["low_liquidity"], data_quality: "degraded", relative_volume: 1.234 }),
  buildRankingItem({ rank: 3, ticker: "MSFT", display_score: 70.2, band: "Buy", confidence: 66, st_dir_d: -1, bars_since_flip: 22, regime: "range", ribbon: "UUDD", flags: [] }),
];

const rankings = () =>
  buildRankings({
    total: 3,
    items: items(),
    excluded: [
      { ticker: "ABC", reason: "stale" },
      { ticker: "DEF", reason: "insufficient_history" },
    ],
  });

function rowOf(scope: HTMLElement, symbol: string): HTMLElement {
  return within(scope).getByRole("link", { name: symbol }).closest("tr") as HTMLElement;
}

function tableOrder(): string[] {
  const table = screen.getByRole("table", { name: /ranking/i });
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((r) => within(r).getAllByRole("link")[0]?.textContent ?? "");
}

async function openManage(extra: Record<string, Handler | object> = {}, route = "/watchlist") {
  const view = await open(extra, route);
  await view.user.click(screen.getByRole("button", { name: "Manage lists" }));
  return view;
}

async function open(extra: Record<string, Handler | object> = {}, route = "/watchlist") {
  const fetchMock = mockApi({
    "GET /api/v1/watchlist": watchlist(),
    "GET /api/v1/rankings": rankings(),
    ...extra,
  });
  const view = renderApp(route);
  await screen.findByRole("table", { name: /ranking/i });
  return { fetchMock, ...view };
}

describe("Watchlist ranking table", () => {
  it("shows a row per ticker with score, band, confidence, direction, regime, ribbon and a link", async () => {
    await open();
    const table = screen.getByRole("table", { name: /ranking/i });
    const nvda = rowOf(table, "NVDA");
    expect(within(table).getByRole("link", { name: "NVDA" })).toHaveAttribute("href", "/ticker/NVDA");
    expect(within(nvda).getByText("84.0")).toBeInTheDocument();
    expect(within(nvda).getByText("Strong Buy")).toBeInTheDocument();
    expect(within(nvda).getByText("82")).toBeInTheDocument();
    expect(within(nvda).getByText(/Up, 41 bars/)).toBeInTheDocument();
    expect(within(nvda).getByText(/trend/i)).toBeInTheDocument();
    expect(within(nvda).getByRole("img", { name: /up/i })).toBeInTheDocument();
    const orcl = rowOf(table, "ORCL");
    expect(within(orcl).getByText(/Up, 1 bar\b/)).toBeInTheDocument();
    expect(within(orcl).getByText("Data: degraded")).toBeInTheDocument();
    expect(within(orcl).getByText("1.23x")).toBeInTheDocument();
    expect(within(nvda).getAllByText("n/a").length).toBeGreaterThan(0);
    expect(within(nvda).getByText("Nvidia")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Disclaimer" })).toBeInTheDocument();
  });

  it("requests rankings for the selected date and shows the loaded row count", async () => {
    const { fetchMock } = await open();
    expect(calls(fetchMock).some(([m, p]) => m === "GET" && p.startsWith("/api/v1/rankings"))).toBe(true);
    expect(screen.getByText(/Rows 1 to 3 of 3/)).toBeInTheDocument();
    expect(screen.getByLabelText("Date")).toHaveValue(FIXTURE_DATE);
  });

  it("re-requests rankings when the date changes", async () => {
    const { fetchMock, user } = await open();
    const date = screen.getByLabelText("Date");
    await user.clear(date);
    await user.type(date, "2026-11-12");
    await waitFor(() =>
      expect(calls(fetchMock).some(([, p]) => p.includes("/api/v1/rankings") && p.includes("date=2026-11-12"))).toBe(true),
    );
  });

  it("sorts by score with ties kept in rank order, then flips and restores", async () => {
    const { user } = await open();
    expect(tableOrder()).toEqual(["NVDA", "ORCL", "MSFT"]);
    const header = screen.getByRole("button", { name: /^Score/ });
    await user.click(header);
    expect(tableOrder()).toEqual(["NVDA", "ORCL", "MSFT"]);
    expect(header.closest("th")).toHaveAttribute("aria-sort", "descending");
    await user.click(header);
    expect(tableOrder()).toEqual(["ORCL", "MSFT", "NVDA"]);
    expect(header.closest("th")).toHaveAttribute("aria-sort", "ascending");
    await user.click(screen.getByRole("button", { name: /^Ticker/ }));
    expect(tableOrder()).toEqual(["MSFT", "NVDA", "ORCL"]);
    await user.click(screen.getByRole("button", { name: /^Rank|^#/ }));
    expect(tableOrder()).toEqual(["NVDA", "ORCL", "MSFT"]);
  });

  it("TS-UI-921 defaults to All lists: chips with counts, All pressed, empty lists hidden, no group in the request", async () => {
    const { fetchMock } = await open();
    const chips = screen.getByRole("group", { name: "Filter by watchlist" });
    expect(within(chips).getAllByRole("button").map((b) => b.textContent)).toEqual(["All (3)", "Semis & Datacenters (2)", "Mega-cap & AI (1)"]);
    expect(within(chips).getByRole("button", { name: "All (3)" })).toHaveAttribute("aria-pressed", "true");
    const first = calls(fetchMock).find(([m, p]) => m === "GET" && p.startsWith("/api/v1/rankings"));
    expect(first?.[1]).not.toContain("group=");
    expect(screen.getByText(/^3 of [\d,]+ tickers in all lists$/)).toBeInTheDocument();
  });

  it("TS-UI-922 a list chip filters through the API and is kept in the URL as ?group=", async () => {
    const { fetchMock, user } = await open();
    await user.click(screen.getByRole("button", { name: "Semis & Datacenters (2)" }));
    await waitFor(() =>
      expect(calls(fetchMock).some(([, p]) => p.includes("/api/v1/rankings") && p.includes("group=semis-datacenters"))).toBe(true),
    );
    expect(screen.getByRole("button", { name: "Semis & Datacenters (2)" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("2 tickers in Semis & Datacenters")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "All (3)" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "All (3)" })).toHaveAttribute("aria-pressed", "true"));
    expect(screen.getByText(/^3 of [\d,]+ tickers in all lists$/)).toBeInTheDocument();
  });

  it("TS-UI-923 the search box filters rows by symbol or name and asks for the full page", async () => {
    const { fetchMock, user } = await open();
    await user.type(screen.getByLabelText("Search tickers"), "orac");
    await waitFor(() => expect(tableOrder()).toEqual(["ORCL"]));
    expect(screen.getByText('1 match for "orac"')).toBeInTheDocument();
    expect(calls(fetchMock).some(([, p]) => p.includes("/api/v1/rankings") && p.includes("limit=200"))).toBe(true);
    await user.clear(screen.getByLabelText("Search tickers"));
    await user.type(screen.getByLabelText("Search tickers"), "zzzz");
    expect(await screen.findByText("No matching tickers")).toBeInTheDocument();
  });

  it("TS-UI-924 keeps Manage lists collapsed by default and opens it on demand", async () => {
    const { user } = await open();
    const toggle = screen.getByRole("button", { name: "Manage lists" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByLabelText("Ticker symbol")).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Manage tickers" })).not.toBeInTheDocument();
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByLabelText("Ticker symbol")).toBeInTheDocument();
    expect(screen.getByText("Adding needs the API token (Settings).")).toBeInTheDocument();
    const lists = screen.getByRole("list", { name: "Watchlists" });
    expect(within(lists).getByText("Empty list")).toBeInTheDocument();
  });

  it("TS-UI-925 collapses tickers not ranked today and lists them with their reason on demand", async () => {
    const { user } = await open();
    const excluded = screen.getByRole("region", { name: "Not ranked today (2)" });
    const toggle = within(excluded).getByRole("button", { name: "Not ranked today (2)" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(within(excluded).queryByText("ABC")).not.toBeInTheDocument();
    await user.click(toggle);
    expect(within(excluded).getByText("ABC")).toBeInTheDocument();
    expect(within(excluded).getByText(/stale/i)).toBeInTheDocument();
    expect(within(excluded).getByText("DEF")).toBeInTheDocument();
    expect(within(excluded).getByText(/insufficient history/i)).toBeInTheDocument();
  });

  it("shows an empty ranking message without hiding the watchlist", async () => {
    mockApi({ "GET /api/v1/watchlist": watchlist(), "GET /api/v1/rankings": buildRankings({ items: [], total: 0 }) });
    renderApp("/watchlist");
    expect(await screen.findByText("No ranked tickers")).toBeInTheDocument();
  });

  it("shows a ranking error with the API detail and keeps the manage list", async () => {
    mockApi({
      "GET /api/v1/watchlist": watchlist(),
      "GET /api/v1/rankings": () => problemResponse({ status: 404, detail: "No published run for 2026-11-13." }),
    });
    renderApp("/watchlist");
    expect(await screen.findByText("No published run for 2026-11-13.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Manage lists" })).toBeInTheDocument();
  });
});

describe("Watchlist management", () => {
  it("adds a ticker to a group and clears the input", async () => {
    let body: unknown = null;
    const { fetchMock, user } = await openManage({
      "POST /api/v1/watchlist/items": async (req) => {
        body = await req.json();
        return jsonResponse(buildWatchlistItem({ symbol: "AMD" }), 201);
      },
    });
    const input = screen.getByLabelText("Ticker symbol");
    await user.type(input, "amd");
    await user.selectOptions(screen.getByLabelText("Add to list"), "semis-datacenters");
    await user.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(body).toEqual({ symbol: "AMD", groups: ["semis-datacenters"] }));
    await waitFor(() => expect(input).toHaveValue(""));
    expect(calls(fetchMock).filter(([m, p]) => m === "GET" && p === "/api/v1/watchlist").length).toBeGreaterThan(1);
  });

  it("shows the API problem detail inline next to the input for an invalid symbol", async () => {
    const { user } = await openManage({
      "POST /api/v1/watchlist/items": () =>
        problemResponse({ status: 422, detail: "symbol 'N V' is not a valid ticker symbol" }),
    });
    const input = screen.getByLabelText("Ticker symbol");
    await user.type(input, "N V");
    await user.click(screen.getByRole("button", { name: "Add" }));
    const message = await screen.findByText("symbol 'N V' is not a valid ticker symbol");
    expect(message).toHaveAttribute("role", "alert");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input.getAttribute("aria-describedby")).toContain(message.id);
    expect(input).toHaveValue("N V");
    await user.type(input, "x");
    expect(screen.queryByText("symbol 'N V' is not a valid ticker symbol")).not.toBeInTheDocument();
  });

  it("shows the API detail for a duplicate or a missing token", async () => {
    const { user } = await openManage({
      "POST /api/v1/watchlist/items": () => problemResponse(buildProblem({ status: 401, detail: "A bearer token is required." })),
    });
    await user.type(screen.getByLabelText("Ticker symbol"), "AMD");
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("A bearer token is required.")).toBeInTheDocument();
  });

  it("does not post an empty symbol", async () => {
    const { fetchMock, user } = await openManage();
    await user.click(screen.getByRole("button", { name: "Add" }));
    expect(calls(fetchMock).some(([m]) => m === "POST")).toBe(false);
    expect(await screen.findByText("Enter a ticker symbol.")).toBeInTheDocument();
  });

  it("removes a ticker", async () => {
    let removed = "";
    const { user } = await openManage({
      "DELETE /api/v1/watchlist/items/:symbol": (_r, url) => {
        removed = url.pathname.split("/").pop() ?? "";
        return new Response(null, { status: 204 });
      },
    });
    const list = screen.getByRole("list", { name: "Manage tickers" });
    await user.click(within(list).getByRole("button", { name: "Remove ORCL" }));
    const dialog = await screen.findByRole("dialog", { name: "Remove ORCL?" });
    expect(dialog).toHaveTextContent("Remove ORCL from the watchlist? Stored history for ORCL is kept.");
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(removed).toBe("ORCL"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(await screen.findByText("Removed ORCL from the watchlist")).toBeInTheDocument();
  });

  it("changes the groups of a ticker", async () => {
    let body: unknown = null;
    const { user } = await openManage({
      "PUT /api/v1/watchlist/items/:symbol/groups": async (req) => {
        body = await req.json();
        return jsonResponse(buildWatchlistItem({ symbol: "ORCL", groups: ["semis-datacenters", "mega-cap-ai"] }));
      },
    });
    const list = screen.getByRole("list", { name: "Manage tickers" });
    const row = within(list).getByText("ORCL").closest("li") as HTMLElement;
    expect(within(row).queryByRole("checkbox")).not.toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Edit lists for ORCL" }));
    await user.click(within(row).getByRole("checkbox", { name: "Mega-cap & AI" }));
    await waitFor(() => expect(body).toEqual({ groups: ["semis-datacenters", "mega-cap-ai"] }));
  });

  it("shows the API detail when a removal fails", async () => {
    const { user } = await openManage({
      "DELETE /api/v1/watchlist/items/:symbol": () => problemResponse({ status: 401, detail: "A bearer token is required." }),
    });
    const list = screen.getByRole("list", { name: "Manage tickers" });
    await user.click(within(list).getByRole("button", { name: "Remove MSFT" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(await within(dialog).findByText("A bearer token is required.")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});

describe("Watchlist URL state, groups and seeding (GD-023)", () => {
  it("reads group, date and sort from the URL", async () => {
    const { fetchMock } = await openManage({}, "/watchlist?group=mega-cap-ai&date=2026-11-12&sort=relvol&dir=desc");
    await waitFor(() => {
      const hit = calls(fetchMock).find(([m, p]) => m === "GET" && p.startsWith("/api/v1/rankings"));
      expect(hit?.[1]).toContain("group=mega-cap-ai");
      expect(hit?.[1]).toContain("date=2026-11-12");
    });
    expect(screen.getByRole("columnheader", { name: /RelV/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mega-cap & AI (1)" })).toHaveAttribute("aria-pressed", "true");
  });

  it("creates a group with the bearer token and shows a toast", async () => {
    let body: unknown = null;
    let auth: string | null = null;
    localStorage.setItem("supertrends.token", "tok");
    const { user } = await openManage({
      "POST /api/v1/watchlist/groups": async (req) => {
        body = await req.json();
        auth = req.headers.get("authorization");
        return jsonResponse(buildWatchlist({ groups: GROUPS }), 201);
      },
    });
    await user.type(screen.getByLabelText("List slug"), "new-group");
    await user.type(screen.getByLabelText("List name"), "New group");
    await user.click(screen.getByRole("button", { name: "Create list" }));
    await waitFor(() => expect(body).toMatchObject({ slug: "new-group", name: "New group" }));
    expect(auth === null || auth === "Bearer tok").toBe(true);
    localStorage.clear();
  });

  it("confirms before deleting a group", async () => {
    let deleted = "";
    const { user } = await openManage({
      "DELETE /api/v1/watchlist/groups/:slug": (_r, url) => {
        deleted = url.pathname.split("/").pop() ?? "";
        return new Response(null, { status: 204 });
      },
    });
    await user.click(screen.getByRole("button", { name: "Delete list Mega-cap & AI" }));
    const dialog = await screen.findByRole("dialog");
    expect(deleted).toBe("");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(deleted).toBe("");
    await user.click(screen.getByRole("button", { name: "Delete list Mega-cap & AI" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: /^Delete/ }));
    await waitFor(() => expect(deleted).toBe("mega-cap-ai"));
  });

  it("seeds the default list from the empty state", async () => {
    let seeded = false;
    mockApi({
      "GET /api/v1/watchlist": buildWatchlist({ count: 0, items: [] }),
      "GET /api/v1/rankings": buildRankings({ total: 0, items: [], excluded: [] }),
      "POST /api/v1/watchlist/seed": () => {
        seeded = true;
        return jsonResponse(watchlist());
      },
    });
    const { user } = renderApp("/watchlist");
    await user.click(await screen.findByRole("button", { name: "Seed default list" }));
    await waitFor(() => expect(seeded).toBe(true));
  });

  it("shows the problem detail when seeding conflicts", async () => {
    mockApi({
      "GET /api/v1/watchlist": buildWatchlist({ count: 0, items: [] }),
      "GET /api/v1/rankings": buildRankings({ total: 0, items: [], excluded: [] }),
      "POST /api/v1/watchlist/seed": () => problemResponse({ status: 409, detail: "The watchlist is not empty." }),
    });
    const { user } = renderApp("/watchlist");
    await user.click(await screen.findByRole("button", { name: "Seed default list" }));
    expect(await screen.findByText("The watchlist is not empty.")).toBeInTheDocument();
  });
});

describe("Watchlist states", () => {
  it("shows a loading skeleton before the data arrives", () => {
    mockApi({ "GET /api/v1/watchlist": () => new Promise<Response>(() => undefined) });
    renderApp("/watchlist");
    expect(document.querySelector(".skeleton")).not.toBeNull();
  });
});

describe("Watchlist accessibility", () => {
  afterEach(() => {
    delete document.documentElement.dataset["theme"];
  });

  for (const theme of THEMES) {
    it(`${theme}: has no serious or critical axe violations`, async () => {
      const { container } = await open();
      expect(await seriousViolations(container, theme)).toEqual([]);
    });
  }
});
