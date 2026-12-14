// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { screen, waitFor, within } from "@testing-library/react";
import { useUiStore } from "../store/ui";
import { buildRecommendations, buildRunList, buildStatus } from "../test/fixtures";
import { mockApi, renderApp } from "../test/render";
import { APP_VERSION, COPYRIGHT_YEAR, LICENSE_URL, PRIVACY_URL, TERMS_URL } from "../lib/appInfo";

function okApi() {
  return mockApi({
    "GET /api/v1/recommendations/latest": buildRecommendations(),
    "GET /api/v1/runs": buildRunList(),
    "GET /api/v1/watchlist": { id: 1, name: "Default", count: 0, max: 100, groups: [], items: [], benchmarks: [] },
    "GET /api/v1/config/scoring": { version: 3, hash: "sha256:abc1234", document: {}, loaded_at: "2026-11-13T00:00:00Z" },
  });
}

describe("AppShell (DESIGN C-13)", () => {
  it("makes the skip link the first focusable element and points it at main", async () => {
    okApi();
    const { user } = renderApp("/");
    await user.tab();
    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveFocus();
    expect(skip).toHaveAttribute("href", "#main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
  });

  it("shows the product name and the primary navigation with aria-current", () => {
    okApi();
    renderApp("/runs");
    const banner = screen.getByRole("banner");
    expect(within(banner).getByText("Super Trends")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Primary" });
    const names = within(nav).getAllByRole("link").map((a) => a.textContent);
    expect(names).toEqual(["Today", "Watchlist", "Track record", "Trades", "Active trades", "Journal", "Runs", "Guide", "Signals guide", "Settings"]);
    expect(within(nav).getByRole("link", { name: "Runs" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Today" })).not.toHaveAttribute("aria-current");
  });

  it("shows the version and deploy date next to the theme toggle (TS-UI-950)", async () => {
    mockApi({
      "GET /api/v1/recommendations/latest": buildRecommendations(),
      "GET /api/v1/status": buildStatus({ version: "1.0.1", commit: "1d5580b", deployed_at: "2026-12-13T15:04:09Z" }),
    });
    renderApp("/");
    const banner = screen.getByRole("banner");
    expect(await within(banner).findByText("Version 1.0.1, commit 1d5580b, deployed 2026-12-13 15:04 UTC")).toHaveClass("sr-only");
    const info = within(banner).getByTestId("build-info");
    expect(info).toHaveAttribute("title", "Version 1.0.1, commit 1d5580b, deployed 2026-12-13 15:04 UTC");
    expect(info).toHaveTextContent("v1.0.1·2026-12-13");
    expect(info.nextElementSibling).toHaveAccessibleName(/^Theme:/);
  });

  it("shows the bundle version alone until status answers or when no deploy time was recorded (TS-UI-951)", () => {
    okApi();
    renderApp("/");
    const info = within(screen.getByRole("banner")).getByTestId("build-info");
    expect(info).toHaveTextContent(`v${APP_VERSION}`);
    expect(info.querySelector("time")).toBeNull();
  });

  it("toggles the theme light, dark, system, applies it to the document and persists it (TS-UI-048)", async () => {
    okApi();
    const { user } = renderApp("/");
    const toggle = screen.getByRole("button", { name: "Theme: light. Activate to switch to dark." });
    expect(document.documentElement.dataset.theme).toBe("light");
    await user.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(useUiStore.getState().theme).toBe("dark");
    expect(screen.getByRole("button", { name: "Theme: dark. Activate to switch to system." })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Theme: dark/ }));
    expect(useUiStore.getState().theme).toBe("system");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("supertrends.ui") ?? "").toContain('"theme":"system"');
  });

  it("shows the license notice, project statement, license link and version in the footer (TS-UI-036)", () => {
    okApi();
    renderApp("/");
    const footer = screen.getByRole("contentinfo");
    expect(footer).toHaveTextContent("Copyright Serverless Ventures LLC. Noncommercial use only.");
    expect(footer).toHaveTextContent(
      "Super Trends is software for running your own analysis. It provides no signals service. Each user needs their own market data license.",
    );
    expect(within(footer).getByRole("link", { name: "License" })).toHaveAttribute("href", LICENSE_URL);
    expect(footer).toHaveTextContent(`Version ${APP_VERSION}`);
  });

  it("shows the Terms of Use and Privacy Policy links and the copyright line in the footer (TS-UI-912)", () => {
    okApi();
    renderApp("/");
    const footer = screen.getByRole("contentinfo");
    const legal = within(footer).getByRole("navigation", { name: "Legal" });
    expect(within(legal).getByRole("link", { name: "Terms of Use" })).toHaveAttribute("href", TERMS_URL);
    expect(within(legal).getByRole("link", { name: "Privacy Policy" })).toHaveAttribute("href", PRIVACY_URL);
    expect(footer).toHaveTextContent(`© ${COPYRIGHT_YEAR} Serverless Ventures LLC. All rights reserved.`);
    // The license's Required Notice stays: the copyright line adds to it, never replaces it.
    expect(footer).toHaveTextContent("Copyright Serverless Ventures LLC. Noncommercial use only.");
  });

  it("shows the logo beside the product name in the header (TS-UI-911)", () => {
    okApi();
    renderApp("/");
    const banner = screen.getByRole("banner");
    const home = within(banner).getByRole("link", { name: "Super Trends home" });
    expect(home).toHaveAttribute("href", "/");
    const logo = home.querySelector("svg.logo");
    expect(logo).not.toBeNull();
    expect(logo).toHaveAttribute("aria-hidden", "true");
  });

  it("moves focus to the page h1 and updates the document title on route change", async () => {
    okApi();
    const { user } = renderApp("/");
    await waitFor(() => expect(document.title).toBe("Today, 2026-11-13 | Super Trends"));
    await user.click(screen.getByRole("link", { name: "Runs" }));
    const h1 = screen.getByRole("heading", { level: 1, name: "Runs" });
    await waitFor(() => expect(h1).toHaveFocus());
    expect(document.title).toBe("Runs | Super Trends");
  });

  it("does not steal focus on the first render", () => {
    okApi();
    renderApp("/");
    expect(screen.getByRole("heading", { level: 1 })).not.toHaveFocus();
  });
});

describe("Guide and Trades nav (TS-UI-932, ADR-136)", () => {
  it("puts Trades after Track record and Guide after Runs, before Settings, with an accessible name that starts with the visible word (WCAG 2.5.3)", () => {
    okApi();
    renderApp("/guide/risk-and-trades");
    const nav = screen.getByRole("navigation", { name: "Primary" });
    const guide = within(nav).getByRole("link", { name: "Guide: How risk and paper trades work" });
    expect(guide).toHaveTextContent("Guide");
    expect(guide).toHaveAttribute("href", "/guide/risk-and-trades");
    expect(guide).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Trades" })).toHaveAttribute("href", "/trades");
    expect(within(nav).getByRole("link", { name: "Trades" })).not.toHaveAttribute("aria-current");
  });

  it("links Active trades and Journal from the header; only the current view is marked (TS-UI-944)", () => {
    okApi();
    renderApp("/trades/journal");
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(within(nav).getByRole("link", { name: "Active trades" })).toHaveAttribute("href", "/trades/active");
    expect(within(nav).getByRole("link", { name: "Active trades" })).not.toHaveAttribute("aria-current");
    expect(within(nav).getByRole("link", { name: "Journal" })).toHaveAttribute("href", "/trades/journal");
    expect(within(nav).getByRole("link", { name: "Journal" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Trades" })).not.toHaveAttribute("aria-current");
  });

  it("links the guide from the footer", () => {
    okApi();
    renderApp("/");
    const footer = screen.getByRole("contentinfo");
    expect(within(footer).getByRole("link", { name: "How risk and paper trades work" })).toHaveAttribute("href", "/guide/risk-and-trades");
  });
});
