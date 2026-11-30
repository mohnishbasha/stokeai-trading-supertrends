// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useState } from "react";
import { Link } from "react-router";
import { factorLabel, pickCardFactors } from "../lib/factors";
import { useTickerAnalysis } from "../lib/api/hooks";
import type { Pick } from "../lib/api/types";
import { pluralize } from "../lib/format";
import { orderFlowLevelFromFlags, type OrderFlowLevel } from "../lib/quality";
import { Badge } from "./Badge";
import { DataQualityTag } from "./DataQualityTag";
import { FactorBar } from "./FactorBar";
import { Glyph } from "./Glyph";
import { LevelList } from "./LevelList";
import { ScoreDial } from "./ScoreDial";
import { Skeleton } from "./Skeleton";
import { TrendRibbon } from "./TrendRibbon";

type Props = {
  pick: Pick;
  /** Company or ETF name from the watchlist, when known. */
  name?: string | null | undefined;
  /** Display names of the watchlist groups the ticker belongs to. */
  groups: readonly string[];
  /** The as-of date of the run, carried to the Ticker screen. */
  date: string;
};

const HANDLED_FLAGS: ReadonlySet<string> = new Set(["event_risk", "estimated_order_flow", "daily_estimate_flow"]);
const REGIME_WORD: Readonly<Record<string, string>> = { trending: "Trending", ranging: "Ranging", transitional: "Transitional" };

/** "strong_buy" and "Strong Buy" both read "Strong Buy". */
function bandLabel(band: string, side: "buy" | "sell"): string {
  if (band === "") return side === "buy" ? "Buy" : "Sell";
  return band.includes("_") ? band.split("_").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ") : band;
}

function dirWord(dir: number | null | undefined): string {
  return dir === null || dir === undefined ? "n/a" : dir > 0 ? "up" : "down";
}

function flipWord(bars: number | null | undefined): string | null {
  if (bars === null || bars === undefined) return null;
  return bars === 0 ? "flipped today" : `flipped ${pluralize(bars, "bar")} ago`;
}

function numbers(value: unknown): number[] {
  return Array.isArray(value) ? value.filter((v): v is number => typeof v === "number") : [];
}

function numberOrNull(value: unknown): number | null {
  return typeof value === "number" ? value : null;
}

function fibLevels(value: unknown): Record<string, number | null> | null {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return null;
  return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, numberOrNull(v)]));
}

function orderFlowLevel(flags: readonly string[]): OrderFlowLevel | null {
  return orderFlowLevelFromFlags(flags) ?? (flags.includes("estimated_order_flow") ? "daily_estimate" : null);
}

/** DESIGN C-20. Plain text only: never HTML, Markdown or links. */
function NarrativeBlock({ narrative }: { narrative: Pick["narrative"] }) {
  if (narrative === null || narrative === undefined) {
    return <p className="narrative narrative--empty">No narrative stored for this pick</p>;
  }
  const template = narrative.source === "template";
  return (
    <div className="narrative">
      <p>{narrative.text}</p>
      <p className="narrative__source">
        {template ? <Badge kind="info" label="Template" /> : null}
        <span>
          {template
            ? "Template text (the language model was unavailable or its draft was rejected)"
            : `Written by a language model (${narrative.model ?? "unknown model"}) from the computed evidence`}
        </span>
      </p>
    </div>
  );
}

function AllFactors({ ticker, date }: { ticker: string; date: string }) {
  const analysis = useTickerAnalysis(ticker, date);
  if (analysis.isPending) return <Skeleton shape="block" height="6rem" label="Loading all factors" />;
  if (analysis.isError || analysis.data === undefined) return <p role="status">Could not load all factors.</p>;
  const factors = analysis.data.factors;
  const maxAbs = Math.max(0, ...factors.map((f) => Math.abs(f.contribution)));
  return (
    <ul className="factors" aria-label={`All factors for ${ticker}`}>
      {factors.map((f) => (
        <FactorBar
          key={f.id}
          factorId={f.id}
          label={factorLabel(f.id)}
          contribution={f.contribution}
          score={f.score}
          weight={f.weight}
          quality={f.quality}
          reasons={f.reasons}
          maxAbs={maxAbs}
        />
      ))}
    </ul>
  );
}

/** DESIGN C-19. One buy or sell pick; reading order follows the visual order. */
export function PickCard({ pick, name, groups, date }: Props) {
  const [showAll, setShowAll] = useState(false);
  const levels = pick.levels ?? {};
  const shown = pickCardFactors(pick.top_factors, pick.side);
  const maxAbs = Math.max(0, ...shown.map((f) => Math.abs(f.contribution)));
  const flow = orderFlowLevel(pick.flags);
  const otherFlags = pick.flags.filter((f) => !HANDLED_FLAGS.has(f));
  const regime = pick.regime === null || pick.regime === undefined ? null : (REGIME_WORD[pick.regime] ?? pick.regime);
  const flip = flipWord(pick.supertrend.bars_since_flip);
  const caption = [`Supertrend ${dirWord(pick.supertrend.dir_d)} (daily)`, `${dirWord(pick.supertrend.dir_w)} (weekly)`, flip]
    .filter((p): p is string => p !== null)
    .join(", ");
  const confidence = Math.round(pick.confidence);

  return (
    <li className="pick-card-item">
      <article className={`pick-card pick-card--${pick.side}`} aria-label={`${pick.side === "buy" ? "Buy" : "Sell"} pick ${pick.rank}: ${pick.ticker}`}>
        <header className="pick-card__header">
          <span className="pick-card__rank mono">{pick.rank}</span>
          <Link to={`/ticker/${pick.ticker}`} className="pick-card__ticker mono">
            {pick.ticker}
          </Link>
          {name !== null && name !== undefined && name !== "" ? <span className="pick-card__name">{name}</span> : null}
          <Badge kind={pick.side} label={bandLabel(pick.band, pick.side)} />
        </header>
        <div className="pick-card__score">
          <ScoreDial score={pick.display_score} band={pick.band} />
          <div className="pick-card__confidence">
            <p>Confidence {confidence} of 100</p>
            <span className="pick-card__meter" aria-hidden="true">
              <span style={{ width: `${Math.min(100, Math.max(0, confidence))}%` }} />
            </span>
          </div>
        </div>
        <TrendRibbon ribbon={pick.ribbon} barsSinceFlip={pick.supertrend.bars_since_flip} />
        <p className="pick-card__caption">{caption}</p>
        {pick.days_on_list === null || pick.days_on_list === undefined ? null : (
          <p className="pick-card__days">Day {pick.days_on_list} on the list</p>
        )}
        <section aria-label={`Why ${pick.ticker}`} className="pick-card__why">
          <ul className="factors">
            {shown.map((f) => (
              <FactorBar
                key={f.id}
                factorId={f.id}
                label={factorLabel(f.id)}
                contribution={f.contribution}
                score={null}
                weight={null}
                quality="ok"
                reasons={[]}
                maxAbs={maxAbs}
              />
            ))}
          </ul>
          <button type="button" className="pick-card__more" aria-expanded={showAll} onClick={() => setShowAll((v) => !v)}>
            <Glyph shape={showAll ? "chevron-up" : "chevron-down"} />
            <span>{showAll ? "Hide all factors" : "Show all 12 factors"}</span>
          </button>
          {showAll ? <AllFactors ticker={pick.ticker} date={date} /> : null}
        </section>
        <NarrativeBlock narrative={pick.narrative} />
        <LevelList
          invalidation={{ level: pick.invalidation.level, rule: pick.invalidation.rule }}
          expected1dMove={pick.expected_1d_move}
          nextTarget={numberOrNull(levels["next_target"])}
          resistance={numbers(levels["resistance"])}
          support={numbers(levels["support"])}
          fib={fibLevels(levels["fib"])}
          cloud3450={Array.isArray(levels["cloud_34_50"]) ? (levels["cloud_34_50"] as unknown[]).map(numberOrNull) : null}
        />
        <div className="pick-card__flags">
          {pick.flags.includes("event_risk") ? (
            <span className="flag flag--event">
              <Glyph shape="warn" />
              <span>Event risk</span>
            </span>
          ) : null}
          {flow !== null ? <DataQualityTag kind="order_flow" level={flow} /> : null}
          {regime !== null ? <span className="chip">{regime}</span> : null}
          {otherFlags.map((f) => (
            <span key={f} className="chip">
              {f.replace(/_/g, " ")}
            </span>
          ))}
          {groups.map((g) => (
            <span key={g} className="chip chip--group">
              {g}
            </span>
          ))}
        </div>
        <footer className="pick-card__footer">
          <Link to={`/ticker/${pick.ticker}?date=${date}`} aria-label={`Details for ${pick.ticker}`}>
            Details
          </Link>
        </footer>
      </article>
    </li>
  );
}
