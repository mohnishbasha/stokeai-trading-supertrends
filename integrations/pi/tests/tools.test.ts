// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { describe, expect, it } from "vitest";

import { DISCLAIMER, makeTools, rankingPage, recommendations, run, textOf } from "./helpers.js";

const SUFFIX =
  "Informational market analysis only. Super Trends places no trades and gives no personalized advice.";
const DATE = "^\\d{4}-\\d{2}-\\d{2}$";
const TICKER = "^[A-Za-z][A-Za-z0-9.\\-]{0,9}$";

interface Schema {
  type: string;
  properties: Record<string, Record<string, unknown>>;
  required?: string[];
  additionalProperties: boolean;
}

describe("TS-MCP-014 tool schemas mirror the MCP tools", () => {
  const { tools } = makeTools(() => ({}));

  it("registers the seven MCP tools", () => {
    expect([...tools.keys()].sort()).toEqual([
      "supertrends_analyze",
      "supertrends_rank",
      "supertrends_recommend",
      "supertrends_run",
      "supertrends_status",
      "supertrends_track_record",
      "supertrends_watchlist",
    ]);
  });

  it("ends every description with the disclaimer sentence and closes every object", () => {
    for (const tool of tools.values()) {
      expect(tool.description.endsWith(SUFFIX)).toBe(true);
      const schema = tool.parameters as unknown as Schema;
      expect(schema.type).toBe("object");
      expect(schema.additionalProperties).toBe(false);
    }
  });

  it("uses the shared date and ticker patterns", () => {
    const schema = (name: string) => tools.get(name)?.parameters as unknown as Schema;
    for (const name of ["supertrends_recommend", "supertrends_analyze", "supertrends_rank", "supertrends_run"]) {
      expect(schema(name).properties["date"]?.["pattern"]).toBe(DATE);
    }
    expect(schema("supertrends_analyze").properties["ticker"]?.["pattern"]).toBe(TICKER);
    expect(schema("supertrends_watchlist").properties["ticker"]?.["pattern"]).toBe(TICKER);
    const track = schema("supertrends_track_record");
    expect(track.properties["from"]?.["pattern"]).toBe(DATE);
    expect(track.properties["to"]?.["pattern"]).toBe(DATE);
  });

  it("matches the per-tool required fields, bounds and enums", () => {
    const schema = (name: string) => tools.get(name)?.parameters as unknown as Schema;
    expect(schema("supertrends_analyze").required).toEqual(["ticker"]);
    expect(schema("supertrends_recommend").required ?? []).toEqual([]);
    expect(schema("supertrends_status").properties).toEqual({});
    const top = schema("supertrends_rank").properties["top"];
    expect(top).toMatchObject({ type: "integer", minimum: 1, maximum: 300, default: 20 });
    const watch = schema("supertrends_watchlist");
    expect(watch.required).toEqual(["action"]);
    expect(watch.properties["action"]?.["enum"]).toEqual(["list", "add", "remove"]);
    expect(schema("supertrends_track_record").properties["side"]?.["enum"]).toEqual(["buy", "sell"]);
  });
});

describe("supertrends_recommend", () => {
  it("reads the latest picks and keeps the disclaimer", async () => {
    const { tools, calls } = makeTools(() => ({ body: recommendations }));
    const result = await run(tools.get("supertrends_recommend"), {});
    expect(calls).toHaveLength(1);
    expect(calls[0]?.method).toBe("GET");
    expect(calls[0]?.path).toBe("/api/v1/recommendations/latest");
    expect(textOf(result)).toContain("AAPL");
    expect(textOf(result)).toContain("XYZ");
    expect(textOf(result).endsWith(DISCLAIMER)).toBe(true);
    expect((result.details as { disclaimer: string }).disclaimer).toBe(DISCLAIMER);
  });

  it("reads a given date", async () => {
    const { tools, calls } = makeTools(() => ({ body: recommendations }));
    await run(tools.get("supertrends_recommend"), { date: "2026-11-13" });
    expect(calls[0]?.path).toBe("/api/v1/recommendations");
    expect(calls[0]?.url.searchParams.get("date")).toBe("2026-11-13");
  });

  it("says so when a side has no pick", async () => {
    const empty = { ...recommendations, buys: [], sells: [], nearest_miss: { buy: { ticker: "NEAR", display_score: 61, reason: "below threshold" } } };
    const { tools } = makeTools(() => ({ body: empty }));
    const text = textOf(await run(tools.get("supertrends_recommend"), {}));
    expect(text).toContain("No buy pick");
    expect(text).toContain("NEAR");
    expect(text.endsWith(DISCLAIMER)).toBe(true);
  });

  it("rejects a malformed date without calling the API", async () => {
    const { tools, calls } = makeTools(() => ({ body: recommendations }));
    await expect(run(tools.get("supertrends_recommend"), { date: "13-11-2026" })).rejects.toThrow(/date/);
    expect(calls).toHaveLength(0);
  });
});

describe("supertrends_analyze", () => {
  const analysis = {
    ticker: "AAPL",
    name: "Apple Inc.",
    date: "2026-11-13",
    run_id: "r1",
    status: "scored",
    display_score: 82.1,
    band: "strong",
    confidence: 71,
    candidate: "buy",
    regime: "trending",
    factors: [{ id: "trend", score: 0.8 }],
    narrative: { text: "Trend is intact.", source: "template" },
    disclaimer: DISCLAIMER,
  };

  it("uppercases the ticker and passes the date", async () => {
    const { tools, calls } = makeTools(() => ({ body: analysis }));
    const result = await run(tools.get("supertrends_analyze"), { ticker: "aapl", date: "2026-11-13" });
    expect(calls[0]?.path).toBe("/api/v1/tickers/AAPL/analysis");
    expect(calls[0]?.url.searchParams.get("date")).toBe("2026-11-13");
    expect(textOf(result)).toContain("Trend is intact.");
    expect(textOf(result).endsWith(DISCLAIMER)).toBe(true);
  });

  it("omits the date query when none is given", async () => {
    const { tools, calls } = makeTools(() => ({ body: analysis }));
    await run(tools.get("supertrends_analyze"), { ticker: "BRK.B" });
    expect(calls[0]?.path).toBe("/api/v1/tickers/BRK.B/analysis");
    expect(calls[0]?.url.search).toBe("");
  });

  it("rejects a bad ticker before calling the API", async () => {
    const { tools, calls } = makeTools(() => ({ body: analysis }));
    await expect(run(tools.get("supertrends_analyze"), { ticker: "../x" })).rejects.toThrow(/ticker/);
    await expect(run(tools.get("supertrends_analyze"), {})).rejects.toThrow(/ticker/);
    expect(calls).toHaveLength(0);
  });

  it("explains an excluded ticker", async () => {
    const excluded = { ...analysis, status: "excluded", exclusion_reason: "insufficient history", display_score: null };
    const { tools } = makeTools(() => ({ body: excluded }));
    expect(textOf(await run(tools.get("supertrends_analyze"), { ticker: "NEW" }))).toContain("insufficient history");
  });
});

describe("supertrends_rank", () => {
  it("defaults to the top 20 in one request", async () => {
    const { tools, calls } = makeTools((url) =>
      ({ body: rankingPage(Number(url.searchParams.get("offset") ?? 0), 20, 198, Number(url.searchParams.get("limit"))) }),
    );
    const result = await run(tools.get("supertrends_rank"), {});
    expect(calls).toHaveLength(1);
    expect(calls[0]?.path).toBe("/api/v1/rankings");
    expect(calls[0]?.url.searchParams.get("limit")).toBe("20");
    expect(textOf(result).endsWith(DISCLAIMER)).toBe(true);
  });

  it("pages in steps of 200 to reach top", async () => {
    const { tools, calls } = makeTools((url) => {
      const offset = Number(url.searchParams.get("offset") ?? 0);
      const limit = Number(url.searchParams.get("limit"));
      return { body: rankingPage(offset, limit, 500, limit) };
    });
    const result = await run(tools.get("supertrends_rank"), { top: 250, date: "2026-11-13" });
    expect(calls.map((c) => [c.url.searchParams.get("limit"), c.url.searchParams.get("offset") ?? "0"])).toEqual([
      ["200", "0"],
      ["50", "200"],
    ]);
    expect(calls[0]?.url.searchParams.get("date")).toBe("2026-11-13");
    const details = result.details as { items: unknown[]; limit: number; disclaimer: string };
    expect(details.items).toHaveLength(250);
    expect(details.limit).toBe(250);
    expect(details.disclaimer).toBe(DISCLAIMER);
  });

  it("stops when the ranking is exhausted", async () => {
    const { tools, calls } = makeTools((url) => {
      const offset = Number(url.searchParams.get("offset") ?? 0);
      return { body: rankingPage(offset, offset === 0 ? 200 : 30, 230, 200) };
    });
    const result = await run(tools.get("supertrends_rank"), { top: 300 });
    expect(calls).toHaveLength(2);
    expect((result.details as { items: unknown[] }).items).toHaveLength(230);
  });

  it("rejects top outside 1..300", async () => {
    const { tools, calls } = makeTools(() => ({ body: rankingPage(0, 1, 1, 1) }));
    await expect(run(tools.get("supertrends_rank"), { top: 0 })).rejects.toThrow(/top/);
    await expect(run(tools.get("supertrends_rank"), { top: 301 })).rejects.toThrow(/top/);
    await expect(run(tools.get("supertrends_rank"), { top: 1.5 })).rejects.toThrow(/top/);
    expect(calls).toHaveLength(0);
  });
});

describe("supertrends_watchlist", () => {
  const watchlist = {
    id: 1,
    name: "Default",
    count: 2,
    max: 100,
    groups: [],
    items: [
      { symbol: "AAPL", name: "Apple", groups: ["tech"] },
      { symbol: "MSFT", name: "Microsoft", groups: [] },
    ],
    benchmarks: ["SPY"],
  };

  it("lists without a token", async () => {
    const { tools, calls } = makeTools(() => ({ body: watchlist }));
    const result = await run(tools.get("supertrends_watchlist"), { action: "list" });
    expect(calls[0]?.path).toBe("/api/v1/watchlist");
    expect(calls[0]?.headers["authorization"]).toBeUndefined();
    expect(textOf(result)).toContain("AAPL");
    expect(result.details).toMatchObject({ action: "list", ok: true });
  });

  it("adds with the bearer token then returns the list", async () => {
    const { tools, calls } = makeTools(
      (_url, init) => (init.method === "POST" ? { status: 201, body: { symbol: "NVDA" } } : { body: watchlist }),
      { token: "s3cret" },
    );
    const result = await run(tools.get("supertrends_watchlist"), { action: "add", ticker: "nvda", groups: ["tech"] });
    expect(calls[0]?.method).toBe("POST");
    expect(calls[0]?.path).toBe("/api/v1/watchlist/items");
    expect(calls[0]?.body).toEqual({ symbol: "NVDA", groups: ["tech"] });
    expect(calls[0]?.headers["authorization"]).toBe("Bearer s3cret");
    expect(calls[1]?.path).toBe("/api/v1/watchlist");
    expect(result.details).toMatchObject({ action: "add", ok: true });
  });

  it("removes an item", async () => {
    const { tools, calls } = makeTools((_url, init) => (init.method === "DELETE" ? { status: 204 } : { body: watchlist }), {
      token: "s3cret",
    });
    const result = await run(tools.get("supertrends_watchlist"), { action: "remove", ticker: "msft" });
    expect(calls[0]?.method).toBe("DELETE");
    expect(calls[0]?.path).toBe("/api/v1/watchlist/items/MSFT");
    expect(result.details).toMatchObject({ action: "remove", ok: true });
  });

  it("requires a ticker for add and remove", async () => {
    const { tools, calls } = makeTools(() => ({ body: watchlist }), { token: "t" });
    await expect(run(tools.get("supertrends_watchlist"), { action: "add" })).rejects.toThrow(/ticker/);
    await expect(run(tools.get("supertrends_watchlist"), { action: "remove" })).rejects.toThrow(/ticker/);
    expect(calls).toHaveLength(0);
  });

  it("refuses writes without a token", async () => {
    const { tools, calls } = makeTools(() => ({ body: watchlist }));
    await expect(run(tools.get("supertrends_watchlist"), { action: "add", ticker: "NVDA" })).rejects.toThrow(
      /SUPERTRENDS_API_TOKEN/,
    );
    expect(calls).toHaveLength(0);
  });

  it("rejects an unknown action", async () => {
    const { tools } = makeTools(() => ({ body: watchlist }));
    await expect(run(tools.get("supertrends_watchlist"), { action: "drop" })).rejects.toThrow(/action/);
  });
});

describe("supertrends_status and supertrends_track_record", () => {
  it("reads the status", async () => {
    const status = {
      version: "1.0.0",
      latest_run: { id: "r1", trade_date: "2026-11-13", state: "published" },
      active_run: null,
      last_completed_session: "2026-11-13",
      providers: { market: { status: "ok" } },
    };
    const { tools, calls } = makeTools(() => ({ body: status }));
    const result = await run(tools.get("supertrends_status"), {});
    expect(calls[0]?.path).toBe("/api/v1/status");
    expect(textOf(result)).toContain("published");
    expect(textOf(result)).toContain("2026-11-13");
  });

  it("passes the track-record filters and keeps the disclaimer", async () => {
    const record = {
      stats: [{ side: "buy", horizon_days: 5, band: null, n: 12, small_sample: false, hit_rate: 0.58, mean_excess_pct: 0.9 }],
      picks: [],
      picks_total: 12,
      disclaimer: DISCLAIMER,
    };
    const { tools, calls } = makeTools(() => ({ body: record }));
    const result = await run(tools.get("supertrends_track_record"), { from: "2026-01-01", to: "2026-11-13", side: "buy" });
    expect(calls[0]?.path).toBe("/api/v1/track-record");
    expect(calls[0]?.url.searchParams.get("from")).toBe("2026-01-01");
    expect(calls[0]?.url.searchParams.get("to")).toBe("2026-11-13");
    expect(calls[0]?.url.searchParams.get("side")).toBe("buy");
    expect(textOf(result).endsWith(DISCLAIMER)).toBe(true);
  });

  it("rejects a bad side", async () => {
    const { tools } = makeTools(() => ({ body: {} }));
    await expect(run(tools.get("supertrends_track_record"), { side: "hold" })).rejects.toThrow(/side/);
  });
});

describe("API errors", () => {
  it("surfaces the problem title and detail", async () => {
    const { tools } = makeTools(() => ({
      status: 404,
      body: { type: "urn:supertrends:problem:not-found", title: "Not found", status: 404, detail: "Unknown ticker: ZZZZ." },
    }));
    await expect(run(tools.get("supertrends_analyze"), { ticker: "ZZZZ" })).rejects.toThrow(
      "Not found: Unknown ticker: ZZZZ.",
    );
  });

  it("copes with a non-JSON error body", async () => {
    const { tools } = makeTools(() => ({ status: 502, text: "bad gateway" }));
    await expect(run(tools.get("supertrends_status"), {})).rejects.toThrow(/502/);
  });

  it("reports an unreachable API without the token", async () => {
    const tools = makeTools(() => ({}), { token: "s3cret" });
    const failing = new (await import("../src/client.js")).ApiClient({
      baseUrl: "http://api.test:8080",
      token: "s3cret",
      fetch: (() => Promise.reject(new TypeError("fetch failed"))) as unknown as typeof fetch,
    });
    const { createTools } = await import("../src/tools.js");
    const status = createTools(failing).find((t) => t.name === "supertrends_status");
    const error = await run(status, {}).catch((e: unknown) => e as Error);
    expect(error).toBeInstanceOf(Error);
    expect((error as Error).message).toMatch(/http:\/\/api\.test:8080/);
    expect((error as Error).message).not.toContain("s3cret");
    expect(tools.tools.size).toBe(7);
  });
});
