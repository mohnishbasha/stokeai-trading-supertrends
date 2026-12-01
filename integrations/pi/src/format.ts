// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** Fallback when an API payload lacks its own `disclaimer` field. */
export const FALLBACK_DISCLAIMER =
  "Informational market analysis only. Super Trends places no trades and gives no personalized advice.";

type Json = Record<string, unknown>;

function obj(value: unknown): Json {
  return value && typeof value === "object" ? (value as Json) : {};
}

function list(value: unknown): Json[] {
  return Array.isArray(value) ? value.map(obj) : [];
}

function str(value: unknown, fallback = "n/a"): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : fallback;
}

function num(value: unknown, digits = 1): string {
  return typeof value === "number" ? value.toFixed(digits) : "n/a";
}

export function disclaimerOf(data: unknown): string {
  const d = obj(data)["disclaimer"];
  return typeof d === "string" && d ? d : FALLBACK_DISCLAIMER;
}

/** Text summaries of anything that carries picks or scores end with the disclaimer. */
export function withDisclaimer(body: string, data: unknown): string {
  return `${body}\n\n${disclaimerOf(data)}`;
}

function pickLine(p: Json): string {
  return `  ${str(p["rank"])}. ${str(p["ticker"])}  score ${num(p["display_score"])}  ${str(p["band"])}  confidence ${str(p["confidence"])}`;
}

export function formatRecommendations(data: unknown): string {
  const d = obj(data);
  const lines = [`Super Trends picks for ${str(d["date"])} (regime ${str(d["market_regime"], "unknown")})`];
  const miss = obj(d["nearest_miss"]);
  for (const side of ["buy", "sell"] as const) {
    const picks = list(d[`${side}s`]);
    lines.push("", `${side === "buy" ? "Buys" : "Sells"}:`);
    if (picks.length > 0) {
      lines.push(...picks.map(pickLine));
    } else {
      const near = obj(miss[side]);
      const hint = near["ticker"]
        ? ` Nearest miss: ${str(near["ticker"])} (${num(near["display_score"])}), ${str(near["reason"], "below threshold")}.`
        : "";
      lines.push(`  No ${side} pick today.${hint}`);
    }
  }
  const also = list(d["also_qualified"]);
  if (also.length > 0) lines.push("", `Also qualified: ${also.map((a) => str(a["ticker"])).join(", ")}`);
  return withDisclaimer(lines.join("\n"), data);
}

export function formatAnalysis(data: unknown): string {
  const d = obj(data);
  const name = typeof d["name"] === "string" ? ` (${d["name"]})` : "";
  const lines = [`${str(d["ticker"])}${name} on ${str(d["date"])}`];
  if (d["status"] === "excluded") {
    lines.push(`Excluded from scoring: ${str(d["exclusion_reason"], "reason not recorded")}.`);
  } else {
    lines.push(
      `Score ${num(d["display_score"])} (${str(d["band"])}), confidence ${str(d["confidence"])}, regime ${str(d["regime"])}, candidate ${str(d["candidate"], "none")}.`,
    );
    const factors = list(d["factors"]);
    if (factors.length > 0) {
      lines.push("Factors: " + factors.map((f) => `${str(f["id"])} ${num(f["score"], 2)}`).join(", "));
    }
  }
  const narrative = obj(d["narrative"])["text"];
  if (typeof narrative === "string") lines.push("", narrative);
  return withDisclaimer(lines.join("\n"), data);
}

export function formatRankings(data: unknown): string {
  const d = obj(data);
  const items = list(d["items"]);
  const lines = [`Super Trends ranking for ${str(d["date"])}: top ${items.length} of ${str(d["total"])}`];
  for (const i of items) {
    const picked = typeof i["picked"] === "string" ? `  [${i["picked"]}]` : "";
    lines.push(`  ${str(i["rank"])}. ${str(i["ticker"])}  score ${num(i["display_score"])}  ${str(i["band"])}  confidence ${str(i["confidence"])}${picked}`);
  }
  return withDisclaimer(lines.join("\n"), data);
}

export function formatStatus(data: unknown): string {
  const d = obj(data);
  const latest = obj(d["latest_run"]);
  const active = d["active_run"] ? obj(d["active_run"]) : undefined;
  const lines = [
    `Super Trends ${str(d["version"])} (${str(d["env"], "unknown env")})`,
    `Last completed session: ${str(d["last_completed_session"])}`,
    latest["id"]
      ? `Latest run: ${str(latest["trade_date"])} ${str(latest["state"])} (${str(latest["id"])})`
      : "Latest run: none yet",
    active ? `Active run: ${str(active["id"])} ${str(active["state"])}` : "Active run: none",
  ];
  for (const [name, p] of Object.entries(obj(d["providers"]))) {
    lines.push(`Provider ${name}: ${str(obj(p)["status"])}`);
  }
  return lines.join("\n");
}

export function formatTrackRecord(data: unknown): string {
  const d = obj(data);
  const lines = [`Super Trends track record: ${str(d["picks_total"], "0")} past picks`];
  for (const s of list(d["stats"]).filter((x) => x["band"] == null)) {
    const small = s["small_sample"] === true ? " (small sample)" : "";
    lines.push(
      `  ${str(s["side"])} ${str(s["horizon_days"])}d: n=${str(s["n"])}${small}, hit rate ${num(typeof s["hit_rate"] === "number" ? s["hit_rate"] * 100 : undefined, 0)}%, mean excess ${num(s["mean_excess_pct"], 2)}%`,
    );
  }
  return withDisclaimer(lines.join("\n"), data);
}

export function formatWatchlist(data: unknown, action: string): string {
  const d = obj(data);
  const items = list(d["items"]);
  const symbols = items.map((i) => str(i["symbol"])).join(", ") || "empty";
  const verb = action === "list" ? "" : `${action} done. `;
  return `${verb}Watchlist ${str(d["name"], "")} (${items.length}): ${symbols}`.replace("  ", " ");
}

export function formatRun(data: Json): string {
  const state = str(data["state"]);
  if (state === "market_closed") return "No run queued: the market is closed for the requested date.";
  if (state === "already_running") return `A run is already in progress (${str(data["active_run_id"])}).`;
  return `Run ${str(data["run_id"])} for ${str(data["trade_date"])}: ${state}`;
}
