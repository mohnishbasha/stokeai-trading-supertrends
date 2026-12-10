// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ApiClient } from "./client.js";
import { formatAnalysis, formatRankings, formatRecommendations } from "./format.js";
import { checkTop, fetchAnalysis, fetchRankings, fetchRecommendations } from "./tools.js";

export const SUBCOMMANDS = ["today", "analyze", "rank"] as const;

export const USAGE = [
  "Usage: /supertrends today",
  "       /supertrends analyze <ticker>",
  "       /supertrends rank [top]",
].join("\n");

/** Run one `/supertrends` invocation and return the text to show. Errors become text. */
export async function runSuperTrendsCommand(args: string, client: ApiClient): Promise<string> {
  const [sub, ...rest] = args.trim().split(/\s+/).filter(Boolean);
  try {
    switch (sub) {
      case "today":
        return formatRecommendations(await fetchRecommendations(client, undefined));
      case "analyze": {
        const ticker = rest[0];
        if (!ticker || !/^[A-Za-z][A-Za-z0-9.-]{0,9}$/.test(ticker)) return USAGE;
        return formatAnalysis(await fetchAnalysis(client, ticker.toUpperCase(), undefined));
      }
      case "rank": {
        const raw = rest[0];
        if (raw !== undefined && !/^\d+$/.test(raw)) return USAGE;
        const top = raw === undefined ? 20 : checkTop(Number(raw));
        return formatRankings(await fetchRankings(client, top, undefined));
      }
      default:
        return USAGE;
    }
  } catch (error) {
    return error instanceof Error ? error.message : String(error);
  }
}
