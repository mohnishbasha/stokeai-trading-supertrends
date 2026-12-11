// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, within } from "@testing-library/react";
import { TOKEN_STORAGE_KEY, TOKEN_WARNING, useUiStore } from "../store/ui";
import { buildConfig, buildStatus, buildTradingStatus } from "../test/fixtures";
import { mockApi, renderApp } from "../test/render";

describe("Settings API token (TS-UI-003)", () => {
  beforeEach(() => {
    mockApi({ "GET /api/v1/config/scoring": buildConfig() });
  });

  it("saves a token in memory by default and never renders it", async () => {
    const { user } = renderApp("/settings");
    expect(screen.getByText("No token set")).toBeInTheDocument();
    const input = screen.getByLabelText("API token");
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "off");
    await user.type(input, "s3cret-value");
    await user.click(screen.getByRole("button", { name: "Save token" }));
    expect(useUiStore.getState().token).toBe("s3cret-value");
    expect(screen.getByText("Token set (memory only)")).toBeInTheDocument();
    expect(input).toHaveValue("");
    expect(document.body.textContent ?? "").not.toContain("s3cret-value");
    expect(localStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull();
  });

  it("shows the warning before storing in the browser and stores only once acknowledged", async () => {
    const { user } = renderApp("/settings");
    const remember = screen.getByRole("checkbox", { name: "Remember this token in this browser" });
    expect(remember).toHaveAccessibleDescription(TOKEN_WARNING);
    expect(screen.getByText(TOKEN_WARNING)).toBeInTheDocument();
    await user.click(remember);
    await user.type(screen.getByLabelText("API token"), "s3cret-2");
    await user.click(screen.getByRole("button", { name: "Save token" }));
    expect(useUiStore.getState().tokenWarningAcknowledged).toBe(true);
    expect(localStorage.getItem(TOKEN_STORAGE_KEY)).toBe("s3cret-2");
    expect(screen.getByText("Token set (stored in this browser)")).toBeInTheDocument();
  });

  it("clears the token", async () => {
    useUiStore.getState().setToken("s3cret-3");
    const { user } = renderApp("/settings");
    await user.click(screen.getByRole("button", { name: "Clear token" }));
    expect(useUiStore.getState().token).toBeNull();
    expect(screen.getByText("No token set")).toBeInTheDocument();
  });

  it("chooses the theme", async () => {
    const { user } = renderApp("/settings");
    await user.click(screen.getByRole("radio", { name: "Light" }));
    expect(useUiStore.getState().theme).toBe("light");
  });
});

describe("Settings token naming and Alpaca section (TS-UI-934, ADR-136)", () => {
  it("names the Super Trends API token and says it is not the Alpaca key", async () => {
    mockApi({ "GET /api/v1/config/scoring": buildConfig() });
    renderApp("/settings");
    expect(screen.getByRole("heading", { name: "Super Trends API token" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "API access" })).not.toBeInTheDocument();
    expect(screen.getByText(/It is NOT the Alpaca key/)).toBeInTheDocument();
  });

  it("shows Alpaca market data and paper trading status, server-side key instructions, and the guide link", async () => {
    mockApi({
      "GET /api/v1/config/scoring": buildConfig(),
      "GET /api/v1/status": buildStatus({
        providers: { market: { name: "alternate", status: "ok" }, fundamentals: { name: "fixture", status: "ok" } },
      }),
      "GET /api/v1/trading/status": buildTradingStatus({ gate: "key_missing", enabled: true }),
    });
    renderApp("/settings");
    const section = screen.getByRole("region", { name: "Alpaca" });
    expect(await within(section).findByText(/Alpaca market data is the market data provider: healthy/)).toBeInTheDocument();
    expect(await within(section).findByText(/the paper key pair is missing/)).toBeInTheDocument();
    expect(section).toHaveTextContent("never entered here");
    expect(section).toHaveTextContent("SUPERTRENDS_ALPACA_TRADING_KEY_ID");
    expect(within(section).getByRole("link", { name: "How risk and paper trades work" })).toHaveAttribute("href", "/guide/risk-and-trades");
    expect(within(section).queryByRole("textbox")).not.toBeInTheDocument();
    expect(section.querySelector("input")).toBeNull();
  });

  it("says when Alpaca market data is not in use", async () => {
    mockApi({
      "GET /api/v1/config/scoring": buildConfig(),
      "GET /api/v1/status": buildStatus(),
      "GET /api/v1/trading/status": buildTradingStatus(),
    });
    renderApp("/settings");
    const section = screen.getByRole("region", { name: "Alpaca" });
    expect(await within(section).findByText(/not in use \(the market data provider is fixture\)/)).toBeInTheDocument();
    expect(await within(section).findByText("Paper trading is off.")).toBeInTheDocument();
  });
});
