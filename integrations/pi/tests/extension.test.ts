// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { describe, expect, it, vi } from "vitest";

import { runSuperTrendsCommand } from "../src/commands.js";
import { loadConfig } from "../src/config.js";
import { createExtension } from "../src/index.js";
import { ApiClient } from "../src/client.js";
import { DISCLAIMER, mockFetch, rankingPage, recommendations, type Handler } from "./helpers.js";

const analysis = {
  ticker: "AAPL",
  name: "Apple Inc.",
  date: "2026-11-13",
  status: "scored",
  display_score: 82.1,
  band: "strong",
  confidence: 71,
  candidate: "buy",
  regime: "trending",
  factors: [],
  narrative: { text: "Trend is intact.", source: "template" },
  disclaimer: DISCLAIMER,
};

function api(handler?: Handler) {
  const { fetch: f, calls } = mockFetch(
    handler ??
      ((url) => {
        if (url.pathname.endsWith("/recommendations/latest")) return { body: recommendations };
        if (url.pathname.endsWith("/analysis")) return { body: analysis };
        if (url.pathname.endsWith("/rankings")) return { body: rankingPage(0, 20, 198, 20) };
        return { status: 404, body: { title: "Not found", detail: "no such route" } };
      }),
  );
  return { client: new ApiClient({ baseUrl: "http://api.test:8080", fetch: f }), calls };
}

describe("TS-MCP-015 slash commands call the HTTP API (mocked)", () => {
  it("/supertrends today prints the picks and ends with the disclaimer", async () => {
    const { client, calls } = api();
    const text = await runSuperTrendsCommand("today", client);
    expect(calls[0]?.path).toBe("/api/v1/recommendations/latest");
    expect(text).toContain("AAPL");
    expect(text.endsWith(DISCLAIMER)).toBe(true);
  });

  it("/supertrends analyze <ticker> uppercases the ticker", async () => {
    const { client, calls } = api();
    const text = await runSuperTrendsCommand("analyze aapl", client);
    expect(calls[0]?.path).toBe("/api/v1/tickers/AAPL/analysis");
    expect(text).toContain("Trend is intact.");
    expect(text.endsWith(DISCLAIMER)).toBe(true);
  });

  it("/supertrends rank [top] prints the ranking", async () => {
    const { client, calls } = api();
    const text = await runSuperTrendsCommand("rank 20", client);
    expect(calls[0]?.path).toBe("/api/v1/rankings");
    expect(calls[0]?.url.searchParams.get("limit")).toBe("20");
    expect(text).toContain("T1");
    expect(text.endsWith(DISCLAIMER)).toBe(true);
  });

  it("prints usage for no arguments, unknown subcommands and a missing ticker", async () => {
    const { client, calls } = api();
    for (const args of ["", "bogus", "analyze", "rank x"]) {
      const text = await runSuperTrendsCommand(args, client);
      expect(text).toMatch(/Usage: \/supertrends/);
    }
    expect(calls).toHaveLength(0);
  });

  it("shows an API error as text", async () => {
    const { client } = api(() => ({ status: 404, body: { title: "Not found", detail: "Unknown ticker: ZZZZ." } }));
    expect(await runSuperTrendsCommand("analyze zzzz", client)).toContain("Not found: Unknown ticker: ZZZZ.");
  });
});

describe("configuration", () => {
  it("defaults to the local API and no token", () => {
    expect(loadConfig({})).toEqual({ baseUrl: "http://127.0.0.1:8080" });
  });

  it("reads the URL and token from the environment and trims the slash", () => {
    expect(loadConfig({ SUPERTRENDS_API_URL: "https://st.example.net/", SUPERTRENDS_API_TOKEN: "abc" })).toEqual({
      baseUrl: "https://st.example.net",
      token: "abc",
    });
  });

  it("treats blank values as unset", () => {
    expect(loadConfig({ SUPERTRENDS_API_URL: " ", SUPERTRENDS_API_TOKEN: "" })).toEqual({
      baseUrl: "http://127.0.0.1:8080",
    });
  });
});

describe("extension entry point", () => {
  it("registers the seven tools and the supertrends command", async () => {
    const registerTool = vi.fn();
    const registerCommand = vi.fn();
    const sendMessage = vi.fn();
    const { fetch: f } = mockFetch(() => ({ body: recommendations }));
    createExtension({ env: {}, fetch: f })({ registerTool, registerCommand, sendMessage } as never);
    expect(registerTool).toHaveBeenCalledTimes(7);
    expect(registerCommand).toHaveBeenCalledTimes(1);
    const [name, options] = registerCommand.mock.calls[0] as [string, { handler: (a: string, c: unknown) => Promise<void> }];
    expect(name).toBe("supertrends");
    await options.handler("today", {});
    expect(sendMessage).toHaveBeenCalledTimes(1);
    const message = sendMessage.mock.calls[0]?.[0] as { content: string; display: boolean; customType: string };
    expect(message.display).toBe(true);
    expect(message.customType).toBe("supertrends");
    expect(message.content.endsWith(DISCLAIMER)).toBe(true);
  });

  it("completes subcommands", () => {
    const registerCommand = vi.fn();
    createExtension({ env: {} })({ registerTool: vi.fn(), registerCommand, sendMessage: vi.fn() } as never);
    const options = registerCommand.mock.calls[0]?.[1] as { getArgumentCompletions: (p: string) => { value: string }[] | null };
    expect(options.getArgumentCompletions("a")?.map((i) => i.value)).toEqual(["analyze"]);
    expect(options.getArgumentCompletions("zzz")).toBeNull();
  });

  it("default export uses process.env", async () => {
    const mod = await import("../src/index.js");
    expect(typeof mod.default).toBe("function");
  });
});
