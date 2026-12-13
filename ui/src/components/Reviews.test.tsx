// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen } from "@testing-library/react";
import { buildPickReview, buildRunReviews, buildScoringReview, buildTickerReview, buildRunDetail, buildRunList } from "../test/fixtures";
import { jsonResponse, mockApi, problemResponse, renderApp, renderWithProviders } from "../test/render";
import { TickerReview } from "./TickerReview";
import { ScoringReview } from "../routes/ScoringReview";
import { RunReviews } from "../routes/RunReviews";

describe("TickerReview (ADR-138)", () => {
  it("shows the stance label, summary, concerns, model line and the advisory text", async () => {
    mockApi({ "GET /api/v1/reviews/tickers/:symbol": buildTickerReview() });
    renderWithProviders(<TickerReview symbol="AAPL" />);
    expect(await screen.findByRole("heading", { name: "AI review (advisory)" })).toBeInTheDocument();
    expect(screen.getByText("Evidence is mixed")).toBeInTheDocument();
    expect(screen.getByText("Trend factors agree, volume is thin.")).toBeInTheDocument();
    expect(screen.getByText("Earnings in 3 days")).toBeInTheDocument();
    expect(screen.getByText("Model: narrative-model · 2026-11-13")).toBeInTheDocument();
    expect(screen.getByText(/never changes scores, picks or orders/)).toBeInTheDocument();
  });

  it("labels each stance neutrally", async () => {
    mockApi({ "GET /api/v1/reviews/tickers/:symbol": buildTickerReview({ review: buildPickReview({ stance: "questions" }) }) });
    renderWithProviders(<TickerReview symbol="AAPL" />);
    expect(await screen.findByText("Evidence raises questions")).toBeInTheDocument();
  });

  it("says there is no review yet when enabled", async () => {
    mockApi({ "GET /api/v1/reviews/tickers/:symbol": buildTickerReview({ review: null }) });
    renderWithProviders(<TickerReview symbol="AAPL" />);
    expect(await screen.findByText("No AI review yet.")).toBeInTheDocument();
  });

  it("renders nothing when disabled with no review, and when the request fails", async () => {
    mockApi({ "GET /api/v1/reviews/tickers/:symbol": buildTickerReview({ review: null, enabled: false }) });
    const a = renderWithProviders(<TickerReview symbol="AAPL" />);
    await vi.waitFor(() => expect(a.queryClient.isFetching()).toBe(0));
    expect(a.container).toBeEmptyDOMElement();
    a.unmount();
    mockApi({ "GET /api/v1/reviews/tickers/:symbol": () => problemResponse({ status: 500 }) });
    const b = renderWithProviders(<TickerReview symbol="AAPL" />);
    await vi.waitFor(() => expect(b.queryClient.isFetching()).toBe(0));
    expect(b.container).toBeEmptyDOMElement();
  });
});

describe("RunReviews (ADR-138)", () => {
  it("shows the run summary, concerns and a compact pick review list", async () => {
    mockApi({ "GET /api/v1/reviews/runs/:id": buildRunReviews() });
    renderWithProviders(<RunReviews id="run-1" />);
    expect(await screen.findByRole("heading", { name: "Run review (advisory)" })).toBeInTheDocument();
    expect(screen.getByText("A quiet run.")).toBeInTheDocument();
    expect(screen.getByText("Few sells")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "AAPL" })).toHaveAttribute("href", "/ticker/AAPL");
    expect(screen.getByText("Evidence is mixed")).toBeInTheDocument();
    expect(screen.getByText("Fixture disclaimer: not investment advice.")).toBeInTheDocument();
  });

  it("is hidden when disabled and empty, muted when enabled and empty, and silent on error", async () => {
    mockApi({ "GET /api/v1/reviews/runs/:id": buildRunReviews({ enabled: false, run_review: null, pick_reviews: [] }) });
    const a = renderWithProviders(<RunReviews id="run-1" />);
    await vi.waitFor(() => expect(a.queryClient.isFetching()).toBe(0));
    expect(a.container).toBeEmptyDOMElement();
    a.unmount();
    mockApi({ "GET /api/v1/reviews/runs/:id": buildRunReviews({ run_review: null, pick_reviews: [] }) });
    const b = renderWithProviders(<RunReviews id="run-1" />);
    expect(await screen.findByText("No AI review yet.")).toBeInTheDocument();
    b.unmount();
    mockApi({ "GET /api/v1/reviews/runs/:id": () => problemResponse({ status: 500 }) });
    const c = renderWithProviders(<RunReviews id="run-1" />);
    await vi.waitFor(() => expect(c.queryClient.isFetching()).toBe(0));
    expect(c.container).toBeEmptyDOMElement();
  });

  it("appears inside the expanded run on the Runs page", async () => {
    mockApi({
      "GET /api/v1/runs": buildRunList(),
      "GET /api/v1/runs/:id": buildRunDetail(),
      "GET /api/v1/reviews/runs/:id": buildRunReviews(),
    });
    const { user } = renderApp("/runs");
    await user.click(await screen.findByRole("button", { name: "Details for 2026-11-13" }));
    expect(await screen.findByText("A quiet run.")).toBeInTheDocument();
  });
});

describe("ScoringReview (ADR-138)", () => {
  it("lists suggestions with the reason, measured picks, versions and the adopt text, with no apply button", async () => {
    mockApi({ "GET /api/v1/reviews/scoring": buildScoringReview() });
    renderWithProviders(<ScoringReview />);
    expect(await screen.findByRole("heading", { name: "Scoring suggestions (advisory)" })).toBeInTheDocument();
    expect(screen.getByText("weights.momentum: 0.2 → 0.15")).toBeInTheDocument();
    expect(screen.getByText("Hit rate lags other factors.")).toBeInTheDocument();
    expect(screen.getByText(/Measured picks: 42/)).toBeInTheDocument();
    expect(screen.getByText(/Current scoring version: 1.4.0/)).toBeInTheDocument();
    expect(screen.getByText(/Nothing here is applied/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("renders nothing when disabled with no suggestions, and on error", async () => {
    mockApi({ "GET /api/v1/reviews/scoring": buildScoringReview({ enabled: false, suggestions: [], summary: null }) });
    const a = renderWithProviders(<ScoringReview />);
    await vi.waitFor(() => expect(a.queryClient.isFetching()).toBe(0));
    expect(a.container).toBeEmptyDOMElement();
    a.unmount();
    mockApi({ "GET /api/v1/reviews/scoring": () => jsonResponse({}, 500) });
    const b = renderWithProviders(<ScoringReview />);
    await vi.waitFor(() => expect(b.queryClient.isFetching()).toBe(0));
    expect(b.container).toBeEmptyDOMElement();
  });
});
