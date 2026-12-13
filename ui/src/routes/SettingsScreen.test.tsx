// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import { vi } from "vitest";
import { TOKEN_STORAGE_KEY, useUiStore } from "../store/ui";
import { buildConfig, buildStatus } from "../test/fixtures";
import { mockApi, problemResponse, renderApp } from "../test/render";

const document_ = {
  scoring: { version: 3, min_history_bars: 250, weights: { trend: 0.4 } },
  llm: { model: "model-x", api_key: "sk-LEAK-1", nested: { auth_token: "LEAK-2", password: "LEAK-3" } },
  provider: { name: "fixture", secret_ref: "LEAK-4" },
};

/** The config region once its data has loaded. */
async function configRegion() {
  const region = await screen.findByRole("region", { name: "Scoring config (read only)" });
  await waitFor(() => expect(region).not.toHaveAttribute("aria-busy"));
  return region;
}

describe("Settings scoring config (read only)", () => {
  beforeEach(() => {
    mockApi({ "GET /api/v1/config/scoring": buildConfig({ hash: "sha256:3f9a00c1d2", document: document_ }) });
  });

  it("shows the version, the hash and the document as text", async () => {
    renderApp("/settings");
    const region = await configRegion();
    expect(within(region).getByText("Version 3")).toBeInTheDocument();
    expect(within(region).getByText("sha256:3f9a00c1d2")).toBeInTheDocument();
    expect(within(region).getByText("Edit config/scoring.yaml and re-run to change.")).toBeInTheDocument();
    expect(region).toHaveTextContent('"min_history_bars": 250');
  });

  it("renders no secret-looking keys or their values (TS-UI-037)", async () => {
    renderApp("/settings");
    const region = await configRegion();
    const html = region.innerHTML;
    for (const leaked of ["api_key", "auth_token", "password", "secret_ref", "LEAK"]) {
      expect(html).not.toContain(leaked);
    }
    expect(document.body.textContent ?? "").not.toContain("LEAK");
    expect(html).toContain("model-x");
    expect(screen.getByText("Fields that look like secrets are hidden.")).toBeInTheDocument();
  });

  it("highlights search matches in the text", async () => {
    const { user } = renderApp("/settings");
    const region = await configRegion();
    await user.type(within(region).getByRole("searchbox", { name: "Search config" }), "min_history");
    const marks = region.querySelectorAll("mark");
    expect(marks).toHaveLength(1);
    expect(marks[0]).toHaveTextContent("min_history");
  });

  it("copies the hash", async () => {
    const { user } = renderApp("/settings");
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await user.click(within(await configRegion()).getByRole("button", { name: "Copy hash" }));
    expect(writeText).toHaveBeenCalledWith("sha256:3f9a00c1d2");
    expect(await screen.findByText("Hash copied")).toBeInTheDocument();
  });
});

describe("Settings config states (TS-UI-033)", () => {
  it("shows a skeleton while loading and the local sections at once", () => {
    mockApi({ "GET /api/v1/config/scoring": () => new Promise<Response>(() => undefined) });
    renderApp("/settings");
    expect(screen.getByRole("region", { name: "Scoring config (read only)" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByLabelText("API token")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Dark" })).toBeInTheDocument();
  });

  it("shows ErrorState with Retry when the config fails", async () => {
    mockApi({ "GET /api/v1/config/scoring": () => problemResponse({ detail: "no config" }) });
    renderApp("/settings");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load the scoring config");
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

describe("Settings providers and language model", () => {
  it("shows provider, language model and freshness rows from GET /api/v1/status", async () => {
    mockApi({
      "GET /api/v1/config/scoring": buildConfig(),
      "GET /api/v1/status": buildStatus({
        last_completed_session: "2026-11-13",
        data_freshness: { latest_bar_date: "2026-11-12", seconds_since_session_close: 10, stale_tickers: 1 },
        llm: { provider: "x", model: "model-a", status: "degraded", template_fallback_last_run: 0.62 },
      }),
    });
    renderApp("/settings");
    const region = await screen.findByRole("region", { name: "Providers and language model" });
    expect(await within(region).findByText(/Market data/)).toBeInTheDocument();
    expect(region).toHaveTextContent("62 percent of narratives used template text in the latest run");
    expect(region).toHaveTextContent("Latest bar 2026-11-12. The latest completed session is 2026-11-13.");
  });

  it("lists the language models that wrote narratives, or says none did (TS-UI-945)", async () => {
    mockApi({
      "GET /api/v1/config/scoring": buildConfig(),
      "GET /api/v1/status": buildStatus({
        llm: {
          provider: "openai_compatible",
          model: "model-a",
          status: "ok",
          template_fallback_last_run: 0,
          models_used: [{ model: "model-a", narratives: 12, last_trade_date: "2026-12-01" }],
        },
      }),
    });
    renderApp("/settings");
    const region = await screen.findByRole("region", { name: "Providers and language model" });
    expect(await within(region).findByText("Language models used")).toBeInTheDocument();
    expect(region).toHaveTextContent("model-a: 12 narratives, latest 2026-12-01");
    expect(region).toHaveTextContent("They never change scores, picks, or orders.");
  });

  it("says every narrative came from templates when no model was used (TS-UI-945)", async () => {
    mockApi({ "GET /api/v1/config/scoring": buildConfig(), "GET /api/v1/status": buildStatus() });
    renderApp("/settings");
    const region = await screen.findByRole("region", { name: "Providers and language model" });
    expect(await within(region).findByText(/Every narrative so far comes from templates/)).toBeInTheDocument();
  });

  it("shows the unavailable copy with Retry when the status service fails", async () => {
    mockApi({ "GET /api/v1/config/scoring": buildConfig() });
    renderApp("/settings");
    const region = await screen.findByRole("region", { name: "Providers and language model" });
    expect(await within(region).findByText("Status unavailable. The status service did not answer.")).toBeInTheDocument();
    expect(within(region).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});

describe("Settings token and secrets (TS-UI-037, TS-UI-038)", () => {
  beforeEach(() => {
    mockApi({ "GET /api/v1/config/scoring": buildConfig({ document: document_ }) });
  });

  it("explains read-only mode without a token", async () => {
    renderApp("/settings");
    expect(screen.getByText("Read-only mode: you can view everything but cannot run, add, or remove.")).toBeInTheDocument();
  });

  it("keeps the token in memory by default and never renders it", async () => {
    const { user } = renderApp("/settings");
    await configRegion();
    await user.type(screen.getByLabelText("API token"), "tok-mem-1");
    await user.click(screen.getByRole("button", { name: "Save token" }));
    expect(document.body.innerHTML).not.toContain("tok-mem-1");
    expect(localStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull();
    expect(useUiStore.getState().tokenStorage).toBe("memory");
  });

  it("stores the token in local storage only after the warning is acknowledged", async () => {
    const { user } = renderApp("/settings");
    await user.click(screen.getByRole("checkbox", { name: "Remember this token in this browser" }));
    await user.type(screen.getByLabelText("API token"), "tok-local-1");
    await user.click(screen.getByRole("button", { name: "Save token" }));
    expect(localStorage.getItem(TOKEN_STORAGE_KEY)).toBe("tok-local-1");
    expect(document.body.innerHTML).not.toContain("tok-local-1");
  });
});
