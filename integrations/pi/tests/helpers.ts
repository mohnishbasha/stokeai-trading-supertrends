// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { vi } from "vitest";

import { ApiClient } from "../src/client.js";
import { createTools, type SuperTrendsTool } from "../src/tools.js";

export const DISCLAIMER = "TEST DISCLAIMER: informational only.";

export interface MockReply {
  status?: number;
  body?: unknown;
  /** Raw text body, sent instead of JSON. */
  text?: string;
  headers?: Record<string, string>;
}

export type Handler = (url: URL, init: RequestInit) => MockReply;

export interface Call {
  method: string;
  url: URL;
  path: string;
  headers: Record<string, string>;
  body: unknown;
}

/** A mocked fetch: each request is answered by `handler` and recorded in `calls`. */
export function mockFetch(handler: Handler): { fetch: typeof fetch; calls: Call[] } {
  const calls: Call[] = [];
  const impl = vi.fn((input: string | URL | Request, init?: RequestInit) => {
    const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url);
    const request = init ?? {};
    const reply = handler(url, request);
    calls.push({
      method: request.method ?? "GET",
      url,
      path: url.pathname,
      headers: Object.fromEntries(Object.entries((request.headers ?? {}) as Record<string, string>)),
      body: typeof request.body === "string" ? (JSON.parse(request.body) as unknown) : undefined,
    });
    const status = reply.status ?? 200;
    const noBody = status === 204;
    const text = noBody ? "" : (reply.text ?? JSON.stringify(reply.body ?? {}));
    return Promise.resolve(
      new Response(noBody ? null : text, {
        status,
        headers: { "content-type": "application/json", ...reply.headers },
      }),
    );
  });
  return { fetch: impl as unknown as typeof fetch, calls };
}

export function makeTools(
  handler: Handler,
  options: { token?: string; sleep?: (ms: number) => Promise<void> } = {},
): { tools: Map<string, SuperTrendsTool>; calls: Call[]; sleeps: number[]; client: ApiClient } {
  const { fetch: f, calls } = mockFetch(handler);
  const sleeps: number[] = [];
  const client = new ApiClient({
    baseUrl: "http://api.test:8080",
    ...(options.token === undefined ? {} : { token: options.token }),
    fetch: f,
  });
  const tools = createTools(client, {
    pollIntervalMs: 2000,
    sleep:
      options.sleep ??
      ((ms: number) => {
        sleeps.push(ms);
        return Promise.resolve();
      }),
  });
  return { tools: new Map(tools.map((t) => [t.name, t])), calls, sleeps, client };
}

export async function run(
  tool: SuperTrendsTool | undefined,
  params: Record<string, unknown>,
  onUpdate?: (partial: unknown) => void,
  signal?: AbortSignal,
) {
  if (!tool) throw new Error("tool not registered");
  return tool.execute("call-1", params as never, signal, onUpdate as never, undefined as never);
}

export function textOf(result: { content: { type: string; text?: string }[] }): string {
  return result.content.map((c) => c.text ?? "").join("\n");
}

export const recommendations = {
  date: "2026-11-13",
  run_id: "01JCXRUN",
  market_regime: "trending",
  buys: [{ side: "buy", rank: 1, ticker: "AAPL", display_score: 82.1, band: "strong", confidence: 71 }],
  sells: [{ side: "sell", rank: 1, ticker: "XYZ", display_score: 76.4, band: "moderate", confidence: 55 }],
  also_qualified: [],
  nearest_miss: {},
  excluded: [],
  summary: { tickers_total: 200, tickers_scored: 198 },
  disclaimer: DISCLAIMER,
};

export function rankingPage(offset: number, count: number, total: number, limit: number) {
  return {
    date: "2026-11-13",
    run_id: "01JCXRUN",
    total,
    limit,
    offset,
    items: Array.from({ length: count }, (_, i) => ({
      rank: offset + i + 1,
      ticker: `T${offset + i + 1}`,
      display_score: 90 - (offset + i) * 0.1,
      band: "strong",
      confidence: 60,
      picked: null,
    })),
    excluded: [],
    disclaimer: DISCLAIMER,
  };
}
