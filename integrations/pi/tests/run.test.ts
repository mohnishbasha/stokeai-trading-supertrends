// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { describe, expect, it } from "vitest";

import { makeTools, run, textOf, type Handler } from "./helpers.js";

function runDetail(state: string, extra: Record<string, unknown> = {}) {
  return { id: "01JRUN", trade_date: "2026-11-13", state, error_code: null, error_detail: null, summary: {}, transitions: [], ...extra };
}

function sequence(states: string[], extra: Record<string, unknown> = {}): Handler {
  let polls = 0;
  return (url, init) => {
    if (init.method === "POST") {
      return { status: 202, body: { run_id: "01JRUN", state: "queued", trade_date: "2026-11-13" } };
    }
    expect(url.pathname).toBe("/api/v1/runs/01JRUN");
    const state = states[Math.min(polls, states.length - 1)] ?? "queued";
    polls += 1;
    return { body: runDetail(state, state === "published" ? extra : {}) };
  };
}

describe("TS-MCP-016 supertrends_run streams progress through onUpdate", () => {
  it("emits each state transition and returns the published run", async () => {
    const { tools, calls, sleeps } = makeTools(
      sequence(["queued", "ingesting", "ingesting", "scoring", "published"], { summary: { buys: ["AAPL"], sells: [] } }),
      { token: "t0k" },
    );
    const updates: string[] = [];
    const result = await run(tools.get("supertrends_run"), { date: "2026-11-13" }, (p) =>
      updates.push(textOf(p as { content: { type: string; text?: string }[] })),
    );
    expect(calls[0]?.method).toBe("POST");
    expect(calls[0]?.path).toBe("/api/v1/runs");
    expect(calls[0]?.body).toEqual({ date: "2026-11-13" });
    expect(calls[0]?.headers["authorization"]).toBe("Bearer t0k");
    expect(sleeps.every((ms) => ms === 2000)).toBe(true);
    expect(updates.filter((u) => u.includes("queued"))).toHaveLength(1);
    expect(updates.filter((u) => u.includes("ingesting"))).toHaveLength(1);
    expect(updates.filter((u) => u.includes("scoring"))).toHaveLength(1);
    expect(updates.some((u) => u.includes("published"))).toBe(true);
    expect(result.details).toMatchObject({ run_id: "01JRUN", state: "published", trade_date: "2026-11-13" });
    expect(textOf(result)).toContain("published");
  });

  it("sends no body date when none is given and tolerates a superseded end state", async () => {
    const { tools, calls } = makeTools(sequence(["superseded"]), { token: "t0k" });
    const result = await run(tools.get("supertrends_run"), {});
    expect(calls[0]?.body).toEqual({});
    expect(result.details).toMatchObject({ state: "superseded" });
  });

  it("fails with the run error when the run fails", async () => {
    const handler: Handler = (_url, init) =>
      init.method === "POST"
        ? { status: 202, body: { run_id: "01JRUN", state: "queued", trade_date: "2026-11-13" } }
        : { body: runDetail("failed", { error_code: "provider_down", error_detail: "Market data provider unreachable." }) };
    const { tools } = makeTools(handler, { token: "t0k" });
    await expect(run(tools.get("supertrends_run"), {})).rejects.toThrow(/provider_down.*unreachable/s);
  });

  it("returns market_closed at once", async () => {
    const { tools, calls } = makeTools(() => ({ status: 200, body: { run_id: null, state: "market_closed" } }), { token: "t" });
    const result = await run(tools.get("supertrends_run"), {});
    expect(calls).toHaveLength(1);
    expect(result.details).toMatchObject({ run_id: null, state: "market_closed" });
  });

  it("reports an active run as already_running, not an error", async () => {
    const { tools, calls } = makeTools(
      () => ({ status: 409, body: { title: "Run in progress", status: 409, detail: "Run 01JOLD is already in progress.", active_run_id: "01JOLD" } }),
      { token: "t" },
    );
    const result = await run(tools.get("supertrends_run"), { date: "2026-11-13" });
    expect(calls).toHaveLength(1);
    expect(result.details).toMatchObject({ run_id: null, state: "already_running", active_run_id: "01JOLD" });
  });

  it("requires the token before calling the API", async () => {
    const { tools, calls } = makeTools(() => ({}));
    await expect(run(tools.get("supertrends_run"), {})).rejects.toThrow(/SUPERTRENDS_API_TOKEN/);
    expect(calls).toHaveLength(0);
  });

  it("stops polling when aborted", async () => {
    const controller = new AbortController();
    const { tools, calls } = makeTools(sequence(["queued", "ingesting"]), {
      token: "t",
      sleep: () => {
        controller.abort();
        return Promise.resolve();
      },
    });
    await expect(run(tools.get("supertrends_run"), {}, undefined, controller.signal)).rejects.toThrow(/abort/i);
    expect(calls.length).toBeLessThanOrEqual(3);
  });

  it("gives up after the maximum wait", async () => {
    const { client } = makeTools(sequence(["ingesting"]), { token: "t" });
    const { createTools } = await import("../src/tools.js");
    const tools = createTools(client, { pollIntervalMs: 2000, maxWaitMs: 6000, sleep: () => Promise.resolve() });
    await expect(run(tools.find((t) => t.name === "supertrends_run"), {})).rejects.toThrow(/did not finish/);
  });

  it("rejects a malformed date", async () => {
    const { tools, calls } = makeTools(() => ({}), { token: "t" });
    await expect(run(tools.get("supertrends_run"), { date: "tomorrow" })).rejects.toThrow(/date/);
    expect(calls).toHaveLength(0);
  });
});
