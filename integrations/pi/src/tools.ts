// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { AgentToolResult } from "@earendil-works/pi-agent-core";
import { Type, type TObject, type TSchema } from "typebox";

import { ApiClient, ApiError } from "./client.js";
import {
  formatAnalysis,
  formatRankings,
  formatRecommendations,
  formatRun,
  formatStatus,
  formatTrackRecord,
  formatWatchlist,
} from "./format.js";

export const DISCLAIMER_SUFFIX =
  "Informational market analysis only. Super Trends places no trades and gives no personalized advice.";

const DATE_PATTERN = "^\\d{4}-\\d{2}-\\d{2}$";
const TICKER_PATTERN = "^[A-Za-z][A-Za-z0-9.\\-]{0,9}$";
const SLUG_PATTERN = "^[a-z0-9][a-z0-9-]{0,39}$";
const PAGE_MAX = 200;
const TERMINAL_STATES = new Set(["published", "failed", "superseded"]);

export type ToolResult = AgentToolResult<unknown>;
type Params = Record<string, unknown>;
type Update = ((partial: ToolResult) => void) | undefined;

export interface SuperTrendsTool {
  name: string;
  label: string;
  description: string;
  promptSnippet: string;
  parameters: TObject;
  execute(
    toolCallId: string,
    params: Params,
    signal: AbortSignal | undefined,
    onUpdate: Update,
    ctx?: unknown,
  ): Promise<ToolResult>;
}

export interface ToolOptions {
  /** Delay between run polls. */
  pollIntervalMs?: number;
  /** Give up polling a run after this long. */
  maxWaitMs?: number;
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>;
}

const dateSchema = () => Type.String({ pattern: DATE_PATTERN, description: "Trade date, YYYY-MM-DD" });
const tickerSchema = () =>
  Type.String({ pattern: TICKER_PATTERN, description: "Ticker symbol (uppercased before the call)" });

/** A string enum as plain JSON Schema (`Type.Union` of literals breaks Google models). */
function stringEnum<T extends string>(values: readonly T[], description: string): TSchema {
  return Type.Unsafe<T>({ type: "string", enum: [...values], description });
}

const closed = { additionalProperties: false } as const;

function describe(text: string): string {
  return `${text} ${DISCLAIMER_SUFFIX}`;
}

function reply(text: string, details: unknown): ToolResult {
  return { content: [{ type: "text", text }], details };
}

function checkDate(value: unknown, field = "date"): string | undefined {
  if (value === undefined) return undefined;
  if (typeof value !== "string" || !new RegExp(DATE_PATTERN).test(value)) {
    throw new Error(`Invalid ${field}: expected YYYY-MM-DD.`);
  }
  return value;
}

function checkTicker(value: unknown): string {
  if (typeof value !== "string" || !new RegExp(TICKER_PATTERN).test(value)) {
    throw new Error("Invalid ticker: expected 1 to 10 letters, digits, dots or hyphens, starting with a letter.");
  }
  return value.toUpperCase();
}

export function checkTop(value: unknown): number {
  if (value === undefined) return 20;
  if (typeof value !== "number" || !Number.isInteger(value) || value < 1 || value > 300) {
    throw new Error("Invalid top: expected an integer from 1 to 300.");
  }
  return value;
}

const defaultSleep = (ms: number, signal?: AbortSignal): Promise<void> =>
  new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new Error("Aborted"));
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(new Error("Aborted"));
      },
      { once: true },
    );
  });

export async function fetchRecommendations(client: ApiClient, date: string | undefined, signal?: AbortSignal) {
  return date
    ? client.get<Record<string, unknown>>("/api/v1/recommendations", { date }, signal)
    : client.get<Record<string, unknown>>("/api/v1/recommendations/latest", {}, signal);
}

export async function fetchAnalysis(client: ApiClient, ticker: string, date: string | undefined, signal?: AbortSignal) {
  return client.get<Record<string, unknown>>(`/api/v1/tickers/${encodeURIComponent(ticker)}/analysis`, { date }, signal);
}

/** Fetch the top N ranks, paging by 200 (the API page maximum). */
export async function fetchRankings(
  client: ApiClient,
  top: number,
  date: string | undefined,
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  let items: unknown[] = [];
  let first: Record<string, unknown> | undefined;
  while (items.length < top) {
    const limit = Math.min(PAGE_MAX, top - items.length);
    const page = await client.get<Record<string, unknown>>(
      "/api/v1/rankings",
      { limit, offset: items.length > 0 ? items.length : undefined, date },
      signal,
    );
    first ??= page;
    const got = Array.isArray(page["items"]) ? (page["items"] as unknown[]) : [];
    items = items.concat(got);
    const total = typeof page["total"] === "number" ? page["total"] : Infinity;
    if (got.length < limit || items.length >= total) break;
  }
  return { ...first, items, limit: top, offset: 0 };
}

export function createTools(client: ApiClient, options: ToolOptions = {}): SuperTrendsTool[] {
  const pollIntervalMs = options.pollIntervalMs ?? 2000;
  const maxWaitMs = options.maxWaitMs ?? 30 * 60 * 1000;
  const sleep = options.sleep ?? defaultSleep;

  const recommend: SuperTrendsTool = {
    name: "supertrends_recommend",
    label: "Super Trends picks",
    description: describe("Get the published buy and sell picks for the latest completed session, or for a given date."),
    promptSnippet: "Get today's Super Trends buy and sell picks",
    parameters: Type.Object({ date: Type.Optional(dateSchema()) }, closed),
    async execute(_id, params, signal) {
      const data = await fetchRecommendations(client, checkDate(params["date"]), signal);
      return reply(formatRecommendations(data), data);
    },
  };

  const analyze: SuperTrendsTool = {
    name: "supertrends_analyze",
    label: "Super Trends analysis",
    description: describe("Explain the score, factors and narrative for one ticker in a published run."),
    promptSnippet: "Explain a ticker's Super Trends score and factors",
    parameters: Type.Object({ ticker: tickerSchema(), date: Type.Optional(dateSchema()) }, closed),
    async execute(_id, params, signal) {
      const ticker = checkTicker(params["ticker"]);
      const data = await fetchAnalysis(client, ticker, checkDate(params["date"]), signal);
      return reply(formatAnalysis(data), data);
    },
  };

  const rank: SuperTrendsTool = {
    name: "supertrends_rank",
    label: "Super Trends ranking",
    description: describe("List the top ranked tickers of a published run (default 20, at most 300)."),
    promptSnippet: "List the top ranked Super Trends tickers",
    parameters: Type.Object(
      {
        date: Type.Optional(dateSchema()),
        top: Type.Optional(Type.Integer({ minimum: 1, maximum: 300, default: 20, description: "How many ranks" })),
      },
      closed,
    ),
    async execute(_id, params, signal) {
      const top = checkTop(params["top"]);
      const data = await fetchRankings(client, top, checkDate(params["date"]), signal);
      return reply(formatRankings(data), data);
    },
  };

  const watchlist: SuperTrendsTool = {
    name: "supertrends_watchlist",
    label: "Super Trends watchlist",
    description: describe("List the watchlist, or add or remove a ticker (writes need SUPERTRENDS_API_TOKEN)."),
    promptSnippet: "List or edit the Super Trends watchlist",
    parameters: Type.Object(
      {
        action: stringEnum(["list", "add", "remove"] as const, "What to do"),
        ticker: Type.Optional(tickerSchema()),
        groups: Type.Optional(Type.Array(Type.String({ pattern: SLUG_PATTERN }), { description: "Group slugs for add" })),
      },
      closed,
    ),
    async execute(_id, params, signal) {
      const action = params["action"];
      if (action !== "list" && action !== "add" && action !== "remove") {
        throw new Error("Invalid action: expected list, add or remove.");
      }
      if (action !== "list") {
        const ticker = checkTicker(params["ticker"]);
        if (!client.hasToken) {
          throw new Error("Watchlist changes need an API token: set SUPERTRENDS_API_TOKEN.");
        }
        if (action === "add") {
          const groups = Array.isArray(params["groups"]) ? (params["groups"] as unknown[]) : [];
          await client.post("/api/v1/watchlist/items", { symbol: ticker, groups }, signal);
        } else {
          await client.delete(`/api/v1/watchlist/items/${encodeURIComponent(ticker)}`, signal);
        }
      }
      const data = await client.get<Record<string, unknown>>("/api/v1/watchlist", {}, signal);
      return reply(formatWatchlist(data, action), { action, ok: true, watchlist: data });
    },
  };

  const status: SuperTrendsTool = {
    name: "supertrends_status",
    label: "Super Trends status",
    description: describe("Show service version, latest and active runs, data freshness and provider health."),
    promptSnippet: "Show Super Trends service status",
    parameters: Type.Object({}, closed),
    async execute(_id, _params, signal) {
      const data = await client.get<Record<string, unknown>>("/api/v1/status", {}, signal);
      return reply(formatStatus(data), data);
    },
  };

  const trackRecord: SuperTrendsTool = {
    name: "supertrends_track_record",
    label: "Super Trends track record",
    description: describe("Show hit rates and excess returns of past picks, optionally filtered by date range and side."),
    promptSnippet: "Show the Super Trends track record",
    parameters: Type.Object(
      {
        from: Type.Optional(dateSchema()),
        to: Type.Optional(dateSchema()),
        side: Type.Optional(stringEnum(["buy", "sell"] as const, "Pick side")),
      },
      closed,
    ),
    async execute(_id, params, signal) {
      const side = params["side"];
      if (side !== undefined && side !== "buy" && side !== "sell") throw new Error("Invalid side: expected buy or sell.");
      const data = await client.get<Record<string, unknown>>(
        "/api/v1/track-record",
        { from: checkDate(params["from"], "from"), to: checkDate(params["to"], "to"), side },
        signal,
      );
      return reply(formatTrackRecord(data), data);
    },
  };

  const runTool: SuperTrendsTool = {
    name: "supertrends_run",
    label: "Super Trends run",
    description: describe("Queue a daily run and stream its progress until it is published, failed or superseded."),
    promptSnippet: "Trigger a Super Trends run and watch its progress",
    parameters: Type.Object({ date: Type.Optional(dateSchema()) }, closed),
    async execute(_id, params, signal, onUpdate) {
      const date = checkDate(params["date"]);
      let queued: Record<string, unknown>;
      try {
        queued = await client.post<Record<string, unknown>>("/api/v1/runs", date ? { date } : {}, signal);
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const active = error.problem?.["active_run_id"];
          const details = {
            run_id: null,
            state: "already_running",
            trade_date: date ?? null,
            ...(typeof active === "string" ? { active_run_id: active } : {}),
          };
          return reply(formatRun(details), details);
        }
        throw error;
      }
      const runId = queued["run_id"];
      if (typeof runId !== "string") return reply(formatRun(queued), queued); // market_closed

      const progress = (state: string) =>
        onUpdate?.({ content: [{ type: "text", text: `Run ${runId}: ${state}` }], details: { run_id: runId, state } });
      let last = String(queued["state"] ?? "queued");
      progress(last);
      for (let waited = 0; ; waited += pollIntervalMs) {
        if (waited >= maxWaitMs) {
          throw new Error(`Run ${runId} did not finish within ${Math.round(maxWaitMs / 1000)} s (last state ${last}).`);
        }
        await sleep(pollIntervalMs, signal);
        if (signal?.aborted) throw new Error("Aborted");
        const run = await client.get<Record<string, unknown>>(`/api/v1/runs/${runId}`, {}, signal);
        const state = String(run["state"]);
        if (state !== last) {
          last = state;
          progress(state);
        }
        if (!TERMINAL_STATES.has(state)) continue;
        if (state === "failed") {
          const code = run["error_code"] ? `${String(run["error_code"])}: ` : "";
          throw new Error(`Run ${runId} failed. ${code}${String(run["error_detail"] ?? "no detail recorded")}`);
        }
        const details = {
          run_id: runId,
          state,
          trade_date: run["trade_date"] ?? queued["trade_date"],
          summary: run["summary"],
        };
        return reply(formatRun(details), details);
      }
    },
  };

  return [recommend, analyze, rank, watchlist, status, trackRecord, runTool];
}
