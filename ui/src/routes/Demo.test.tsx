// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import { buildDemo, DEMO_BANNER } from "../test/demoFixture";
import { buildRecommendations, buildRunList } from "../test/fixtures";
import { calls, jsonResponse, mockApi, problemResponse, renderApp, type Handler } from "../test/render";

const ROUTES = ["/", "/ticker/FXL", "/watchlist", "/track-record", "/runs", "/settings", "/demo", "/no/such/page"];

function demoApi(demo: Handler | object = buildDemo()) {
  return mockApi({
    "GET /api/v1/demo": demo,
    "GET /api/v1/recommendations/latest": buildRecommendations(),
    "GET /api/v1/runs": buildRunList(),
  });
}

function notDemoApi(off: Handler = () => new Response(null, { status: 204 })) {
  return mockApi({
    "GET /api/v1/demo": off,
    "GET /api/v1/recommendations/latest": buildRecommendations(),
    "GET /api/v1/runs": buildRunList(),
  });
}

describe("DemoBanner on every route (TS-UI-040)", () => {
  it.each(ROUTES)("shows the banner on %s in demo mode", async (route) => {
    demoApi();
    renderApp(route);
    const banner = await screen.findByRole("region", { name: "Demo mode" });
    expect(banner).toHaveTextContent(DEMO_BANNER);
  });

  it.each(ROUTES)("shows no banner on %s outside demo mode", async (route) => {
    const fetchMock = notDemoApi();
    renderApp(route);
    await waitFor(() => expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/demo"));
    await waitFor(() => expect(screen.getByRole("main")).toBeInTheDocument());
    expect(screen.queryByRole("region", { name: "Demo mode" })).toBeNull();
    expect(screen.queryByText(DEMO_BANNER)).toBeNull();
  });

  it("asks for the demo status once, without retrying", async () => {
    const fetchMock = notDemoApi();
    renderApp("/runs");
    await waitFor(() => expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/demo"));
    await new Promise((r) => setTimeout(r, 50));
    expect(calls(fetchMock).filter(([, p]) => p === "/api/v1/demo")).toHaveLength(1);
  });
});

describe("Demo nav link", () => {
  it("adds Demo after the ten primary links in demo mode", async () => {
    demoApi();
    renderApp("/");
    const nav = screen.getByRole("navigation", { name: "Primary" });
    await within(nav).findByRole("link", { name: "Demo" });
    const names = within(nav).getAllByRole("link").map((a) => a.textContent);
    expect(names).toEqual(["Today", "Watchlist", "Track record", "Trades", "Active trades", "Journal", "Runs", "Guide", "Signals guide", "Settings", "Demo"]);
    expect(within(nav).getByRole("link", { name: "Demo" })).toHaveAttribute("href", "/demo");
  });

  it("has no Demo link outside demo mode", async () => {
    const fetchMock = notDemoApi();
    renderApp("/");
    await waitFor(() => expect(calls(fetchMock).map(([, p]) => p)).toContain("/api/v1/demo"));
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).queryByRole("link", { name: "Demo" })).toBeNull();
  });
});

describe("/demo tour (TS-UI-041)", () => {
  it("lists every matrix function with a link to its screen and its status as text and shape", async () => {
    const demo = buildDemo();
    demoApi(demo);
    renderApp("/demo");
    expect(await screen.findByRole("heading", { level: 1, name: "Demo tour" })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Demo matrix" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(demo.functions.length);
    demo.functions.forEach((fn, i) => {
      const row = rows[i] as HTMLElement;
      expect(row).toHaveTextContent(fn.function);
      expect(row).toHaveTextContent(fn.status);
      expect(row).toHaveTextContent(fn.detail);
      const link = within(row).getByRole("link");
      expect(link).toHaveAttribute("href", fn.screen);
      expect(row.querySelector(`[data-shape]`)).not.toBeNull();
    });
    const shapes = rows.map((r) => r.querySelector("[data-shape]")?.getAttribute("data-shape"));
    expect(new Set(shapes).size).toBe(3); // PASS, FAIL and SKIP each have their own shape
    expect(within(rows[0] as HTMLElement).getByRole("link")).toHaveTextContent("Runs");
    expect(within(rows[1] as HTMLElement).getByRole("link")).toHaveTextContent("Ticker FXL");
    expect(screen.getByText(/5 PASS, 1 FAIL, 5 SKIP/)).toBeInTheDocument();
    expect(document.title).toBe("Demo tour | Super Trends");
  });

  it("shows a skeleton while the matrix is checked", () => {
    demoApi(() => new Promise<Response>(() => undefined));
    renderApp("/demo");
    expect(screen.getByRole("heading", { level: 1, name: "Demo tour" })).toBeInTheDocument();
    expect(document.querySelector('[aria-busy="true"]')).not.toBeNull();
  });

  it("shows the error state with Retry when the check fails, then the table", async () => {
    let fail = true;
    demoApi(() => (fail ? problemResponse({ detail: "The demo check failed.", request_id: "req-demo-1" }) : jsonResponse(buildDemo())));
    const { user } = renderApp("/demo");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not check the demo matrix");
    expect(alert).toHaveTextContent("The demo check failed.");
    expect(alert).toHaveTextContent("Request ID: req-demo-1");
    fail = false;
    await user.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("table", { name: "Demo matrix" })).toBeInTheDocument();
  });

  it("renders the not-found screen outside demo mode", async () => {
    notDemoApi();
    renderApp("/demo");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Demo matrix" })).toBeNull();
  });

  it("still treats a 404 from an older server as demo mode off", async () => {
    notDemoApi(() => problemResponse({ status: 404, title: "Not Found", detail: "Demo mode is off." }));
    renderApp("/demo");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Demo mode" })).toBeNull();
  });
});
