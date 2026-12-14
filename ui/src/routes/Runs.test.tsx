// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import { vi } from "vitest";
import { useUiStore } from "../store/ui";
import { buildRun, buildRunDetail, buildRunList } from "../test/fixtures";
import { calls, jsonResponse, mockApi, problemResponse, renderApp } from "../test/render";
import { SESSION_NOT_COMPLETE } from "./Runs";

// Poll fast in tests; the real interval is 2 seconds (DESIGN 9.5).
vi.mock("../lib/runSteps", async (original) => ({ ...(await original<typeof import("../lib/runSteps")>()), RUN_POLL_MS: 15 }));

const SECRET = "tok-s3cret-runs";
const queued = { run_id: "run-2", state: "queued", trade_date: "2026-11-14" };

/** The Run now button once the history has loaded. */
async function runNow() {
  await screen.findByRole("table", { name: "Runs" });
  return screen.getByRole("button", { name: "Run now" });
}

describe("Runs history (TS-UI-033)", () => {
  it("shows state, started time, duration and picks per run, and the superseding run", async () => {
    mockApi({
      "GET /api/v1/runs": buildRunList([
        buildRun({ id: "run-3", state: "failed", error_code: "scoring_failed", duration_seconds: 100, picks: {} }),
        buildRun({ id: "run-1", duration_seconds: 252, superseded_by: "run-9" }),
      ]),
    });
    renderApp("/runs");
    const table = await screen.findByRole("table", { name: "Runs" });
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("failed");
    expect(rows[1]).toHaveTextContent("1 min 40 s");
    expect(rows[2]).toHaveTextContent("published");
    expect(rows[2]).toHaveTextContent("4 min 12 s");
    expect(rows[2]).toHaveTextContent("2 buys, 1 sell");
    expect(rows[2]).toHaveTextContent("Superseded by run-9");
  });

  it("expands a row to show exclusions with reasons, the config hash and timings", async () => {
    mockApi({
      "GET /api/v1/runs": buildRunList(),
      "GET /api/v1/runs/:id": buildRunDetail({
        config_hash: "sha256:feedbeef",
        summary: { excluded: [{ ticker: "ABC", reason: "stale" }, { ticker: "DEF", reason: "insufficient history" }] },
        transitions: [{ seq: 1, from: "queued", to: "ingesting", at: "2026-11-13T22:30:01Z" }],
      }),
    });
    const { user } = renderApp("/runs");
    const toggle = await screen.findByRole("button", { name: "Details for 2026-11-13" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByText("ABC: stale")).toBeInTheDocument();
    expect(screen.getByText("DEF: insufficient history")).toBeInTheDocument();
    expect(screen.getByText("sha256:feedbeef")).toBeInTheDocument();
    expect(screen.getByText(/ingesting/)).toBeInTheDocument();
  });

  it("says when no tickers were excluded", async () => {
    mockApi({ "GET /api/v1/runs": buildRunList(), "GET /api/v1/runs/:id": buildRunDetail() });
    const { user } = renderApp("/runs");
    await user.click(await screen.findByRole("button", { name: "Details for 2026-11-13" }));
    expect(await screen.findByText("No tickers were excluded.")).toBeInTheDocument();
  });

  it("shows the failed-run text under the history when the newest run failed", async () => {
    mockApi({
      "GET /api/v1/runs": buildRunList([buildRun({ id: "run-3", state: "failed", error_code: "scoring_failed" }), buildRun()]),
      "GET /api/v1/runs/:id": buildRunDetail({
        id: "run-3",
        state: "failed",
        error_detail: "Scoring raised an error.",
        transitions: [{ seq: 4, from: "scoring", to: "failed", at: "2026-11-13T22:33:00Z" }],
      }),
    });
    renderApp("/runs");
    const strip = await screen.findByRole("alert");
    await waitFor(() => expect(strip).toHaveTextContent("The run failed in the scoring step."));
    expect(strip).toHaveTextContent("The previous published result is still the latest. Nothing from this run was published.");
    expect(strip).toHaveTextContent("Scoring raised an error.");
    expect(within(strip).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("keeps Run now visible but disabled while history loads and when it fails", async () => {
    mockApi({ "GET /api/v1/runs": () => new Promise<Response>(() => undefined) });
    const first = renderApp("/runs");
    const button = await screen.findByRole("button", { name: "Run now" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Checking run status")).toBeInTheDocument();
    first.unmount();

    mockApi({ "GET /api/v1/runs": () => problemResponse({ detail: "boom" }) });
    renderApp("/runs");
    expect(await screen.findByText("Could not load run history")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run now" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Run status unknown")).toBeInTheDocument();
  });
});

describe("Run now without a token (TS-UI-029)", () => {
  it("prompts for the token, links to Settings and sends nothing", async () => {
    const fetchMock = mockApi({ "GET /api/v1/runs": buildRunList(), "POST /api/v1/runs": () => jsonResponse(queued, 202) });
    const { user } = renderApp("/runs");
    const button = await runNow();
    expect(button).not.toHaveAttribute("aria-disabled");
    await user.click(button);
    const prompt = await screen.findByRole("region", { name: "API token needed" });
    expect(within(prompt).getByLabelText("API token")).toHaveAttribute("type", "password");
    expect(within(prompt).getByRole("link", { name: "Open Settings" })).toHaveAttribute("href", "/settings");
    expect(calls(fetchMock).some(([method]) => method === "POST")).toBe(false);
  });

  it("starts the run with the entered token and never renders it", async () => {
    const fetchMock = mockApi({
      "GET /api/v1/runs": buildRunList(),
      "POST /api/v1/runs": () => jsonResponse(queued, 202),
      "GET /api/v1/runs/:id": buildRunDetail({ id: "run-2", state: "queued", trade_date: "2026-11-14" }),
    });
    const { user } = renderApp("/runs");
    await user.click(await runNow());
    const prompt = await screen.findByRole("region", { name: "API token needed" });
    await user.type(within(prompt).getByLabelText("API token"), SECRET);
    await user.click(within(prompt).getByRole("button", { name: "Save and run" }));
    await waitFor(() => expect(calls(fetchMock).some(([method]) => method === "POST")).toBe(true));
    const post = calls(fetchMock).find(([method]) => method === "POST");
    expect(post?.[2].headers.get("Authorization")).toBe(`Bearer ${SECRET}`);
    expect(useUiStore.getState().token).toBe(SECRET);
    expect(screen.queryByRole("region", { name: "API token needed" })).not.toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain(SECRET);
  });
});

describe("Run now with a token", () => {
  beforeEach(() => {
    useUiStore.getState().setToken(SECRET);
  });

  it("shows live progress by polling until published, then a status message and a refreshed table (TS-UI-030)", async () => {
    let polls = 0;
    let listed = buildRunList([buildRun()]);
    const fetchMock = mockApi({
      "GET /api/v1/runs": () => jsonResponse(listed),
      "POST /api/v1/runs": () => jsonResponse(queued, 202),
      "GET /api/v1/runs/:id": () => {
        polls += 1;
        const state = polls < 2 ? "computing" : "published";
        if (state === "published") {
          listed = buildRunList([buildRun({ id: "run-2", trade_date: "2026-11-14" }), buildRun()]);
        }
        return jsonResponse(buildRunDetail({ id: "run-2", trade_date: "2026-11-14", state }));
      },
    });
    const { user } = renderApp("/runs");
    await user.click(await runNow());
    const stepper = await screen.findByRole("region", { name: "Active run" });
    await waitFor(() => expect(within(stepper).getByText("computing")).toHaveAttribute("aria-current", "step"));
    expect(stepper).toHaveTextContent("Trade date 2026-11-14");
    expect(await screen.findByText("Run published for 2026-11-14")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Active run" })).not.toBeInTheDocument();
    expect(await screen.findByText("2026-11-14")).toBeInTheDocument();
    expect(calls(fetchMock).filter(([method, path]) => method === "GET" && path === "/api/v1/runs/run-2").length).toBeGreaterThanOrEqual(2);
    expect(await runNow()).not.toHaveAttribute("aria-disabled");
  });

  it("marks the stepper when contact with the run is lost, keeping its last state", async () => {
    let fail = false;
    mockApi({
      "GET /api/v1/runs": buildRunList([buildRun()]),
      "POST /api/v1/runs": () => jsonResponse(queued, 202),
      "GET /api/v1/runs/:id": () => {
        if (fail) return problemResponse({ detail: "down" });
        fail = true;
        return jsonResponse(buildRunDetail({ id: "run-2", trade_date: "2026-11-14", state: "scoring" }));
      },
    });
    const { user } = renderApp("/runs");
    await user.click(await runNow());
    expect(await screen.findByText("Lost contact with the run status. The run may still be going. Retrying.")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Active run" })).getByText("scoring")).toHaveAttribute("aria-current", "step");
  });

  it("disables Run now with a visible reason while a run is in progress (TS-UI-031)", async () => {
    mockApi({
      "GET /api/v1/runs": buildRunList([buildRun({ id: "run-5", state: "ingesting", trade_date: "2026-11-14" }), buildRun()]),
      "GET /api/v1/runs/:id": buildRunDetail({ id: "run-5", state: "ingesting", trade_date: "2026-11-14" }),
    });
    renderApp("/runs");
    const button = await runNow();
    await waitFor(() => expect(button).toHaveAttribute("aria-disabled", "true"));
    expect(screen.getByText("A run is already in progress")).toBeInTheDocument();
    expect(button).toHaveAccessibleDescription("A run is already in progress");
    expect(await screen.findByRole("region", { name: "Active run" })).toHaveTextContent("ingesting");
  });

  it("treats a 409 as a run in progress", async () => {
    const list = vi.fn(() => jsonResponse(buildRunList([buildRun()])));
    mockApi({
      "GET /api/v1/runs": list,
      "POST /api/v1/runs": () => problemResponse({ status: 409, title: "Conflict", detail: "Run run-7 is already in progress." }),
    });
    const { user } = renderApp("/runs");
    await user.click(await runNow());
    expect(await screen.findByText("A run is already in progress")).toBeInTheDocument();
    expect(await runNow()).toHaveAttribute("aria-disabled", "true");
  });

  it("names the run the server says is in progress", async () => {
    mockApi({
      "GET /api/v1/runs": buildRunList([buildRun()]),
      "POST /api/v1/runs": () =>
        problemResponse({ status: 409, type: "urn:supertrends:problem:run-in-progress", title: "Conflict", detail: "Run run-7 is already in progress." }),
    });
    const { user } = renderApp("/runs");
    await user.click(await runNow());
    expect(await screen.findByText("Run run-7 is already in progress.")).toBeInTheDocument();
  });

  it("explains a session that has not closed instead of claiming a run is in progress", async () => {
    mockApi({
      "GET /api/v1/runs": buildRunList([buildRun()]),
      "POST /api/v1/runs": () =>
        problemResponse({ status: 409, type: "urn:supertrends:problem:session-not-complete", title: "Conflict", detail: "session 2026-12-14 is not complete" }),
    });
    const { user } = renderApp("/runs");
    await user.click(await runNow());
    expect(await screen.findByText(SESSION_NOT_COMPLETE)).toBeInTheDocument();
    expect(screen.queryByText("A run is already in progress")).not.toBeInTheDocument();
    expect(await runNow()).not.toHaveAttribute("aria-disabled", "true");
  });

  it("explains a 401 and a 429", async () => {
    let status = 401;
    mockApi({
      "GET /api/v1/runs": buildRunList([buildRun()]),
      "POST /api/v1/runs": () => problemResponse({ status, title: "x", detail: "no" }),
    });
    const { user } = renderApp("/runs");
    await user.click(await runNow());
    expect(await screen.findByText("The token was not accepted. Open Settings to enter a valid token.")).toBeInTheDocument();
    status = 429;
    await user.click(await runNow());
    expect(await screen.findByText("Too many run requests. Wait a moment and try again.")).toBeInTheDocument();
  });

  it("says so when the market is closed", async () => {
    mockApi({
      "GET /api/v1/runs": buildRunList([buildRun()]),
      "POST /api/v1/runs": () => jsonResponse({ run_id: null, state: "market_closed" }),
    });
    const { user } = renderApp("/runs");
    await user.click(await runNow());
    expect(await screen.findByText("The market is closed, so there is no session to run.")).toBeInTheDocument();
  });
});

describe("Runs empty state", () => {
  it("offers Run now", async () => {
    mockApi({ "GET /api/v1/runs": buildRunList([]) });
    renderApp("/runs");
    expect(await screen.findByText("No runs yet")).toBeInTheDocument();
    expect(screen.getByText("Runs are created automatically after the US market close, or you can start one now.")).toBeInTheDocument();
  });
});
