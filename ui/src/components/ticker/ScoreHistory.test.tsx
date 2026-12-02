// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, within } from "@testing-library/react";
import { buildHistory } from "../../test/fixtures";
import { jsonResponse, mockApi, problemResponse, renderWithProviders } from "../../test/render";
import { ScoreHistory } from "./ScoreHistory";

const PATH = "GET /api/v1/tickers/:symbol/history";

describe("ScoreHistory (TS-UI-910)", () => {
  it("renders a captioned table of date, score, band and a text pick label", async () => {
    mockApi({ [PATH]: buildHistory() });
    renderWithProviders(<ScoreHistory symbol="AAPL" />);
    const table = await screen.findByRole("table", { name: /Score history for AAPL/ });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Date", "Score", "Band", "Pick"]);
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("2026-11-13");
    expect(rows[1]).toHaveTextContent("78.4");
    expect(rows[1]).toHaveTextContent("Buy");
    expect(rows[1]).toHaveTextContent("Pick: buy, rank 1");
    expect(rows[2]).toHaveTextContent("Not picked");
  });

  it("marks an excluded day in words, not only by a missing number", async () => {
    const first = buildHistory().scores[0];
    if (first === undefined) throw new Error("fixture");
    mockApi({
      [PATH]: buildHistory({ scores: [{ ...first, display_score: null, band: null, confidence: null, regime: null, status: "excluded" }], picks: [] }),
    });
    renderWithProviders(<ScoreHistory symbol="AAPL" />);
    const row = (await screen.findAllByRole("row"))[1];
    expect(row).toHaveTextContent("Not scored");
    expect(row).toHaveTextContent("Excluded");
  });

  it("shows a skeleton while loading", () => {
    mockApi({ [PATH]: () => new Promise<Response>(() => undefined) });
    const { container } = renderWithProviders(<ScoreHistory symbol="AAPL" />);
    expect(container.querySelector(".skeleton")).not.toBeNull();
    expect(screen.getByRole("heading", { name: "Score history" })).toBeInTheDocument();
  });

  it("says so when the ticker has no history", async () => {
    mockApi({ [PATH]: buildHistory({ scores: [], picks: [] }) });
    renderWithProviders(<ScoreHistory symbol="AAPL" />);
    expect(await screen.findByText(/No score history for AAPL yet/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows an error with Retry when the request fails", async () => {
    mockApi({ [PATH]: () => problemResponse({ status: 500, title: "Server Error", detail: "boom" }) });
    renderWithProviders(<ScoreHistory symbol="AAPL" />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load the score history for AAPL");
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("keeps the ok response parseable", async () => {
    mockApi({ [PATH]: () => jsonResponse(buildHistory()) });
    renderWithProviders(<ScoreHistory symbol="AAPL" />);
    expect(await screen.findByRole("table")).toBeInTheDocument();
  });
});
