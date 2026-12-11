// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, useState } from "react";
import { Link } from "react-router";
import { factorLabel, pickCardFactors } from "../lib/factors";
import { useTickerAnalysis } from "../lib/api/hooks";
import type { Pick } from "../lib/api/types";
import { formatPrice, formatScore, pluralize } from "../lib/format";
import { earningsDateText } from "../lib/regime";
import { orderFlowLevelFromFlags, type OrderFlowLevel } from "../lib/quality";
import { Badge } from "./Badge";
import { EventRiskFlag } from "./EventRisk";
import { NarrativeSource } from "./NarrativeSource";
import { RegimeBadge } from "./RegimeBadge";
import { DataQualityTag } from "./DataQualityTag";
import { FactorBar } from "./FactorBar";
import { Glyph } from "./Glyph";
import { LevelList } from "./LevelList";
import { ScoreBar } from "./ScoreBar";
import { Skeleton } from "./Skeleton";
import { TrendRibbon } from "./TrendRibbon";

type Props = {
  pick: Pick;
  /** Fallback company or ETF name from the watchlist when the pick carries none. */
  name?: string | null | undefined;
  /** Display names of the watchlist groups the ticker belongs to. */
  groups: readonly string[];
  /** The as-of date of the run, carried to the Ticker screen. */
  date: string;
};

const HANDLED_FLAGS: ReadonlySet<string> = new Set(["event_risk", "estimated_order_flow", "daily_estimate_flow"]);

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

/** Narratives longer than this get a three-line clamp and a "Read more" toggle. */
const CLAMP_CHARS = 180;

/** DESIGN C-20. Plain text only: never HTML, Markdown or links. Clamped to three lines. */
function NarrativeBlock({ narrative, ticker }: { narrative: Pick["narrative"]; ticker: string }) {
  const [open, setOpen] = useState(false);
  const textId = useId();
  if (narrative === null || narrative === undefined) {
    return <p className="narrative narrative--empty">No narrative stored for this pick</p>;
  }
  const long = narrative.text.length > CLAMP_CHARS;
  return (
    <div className="narrative">
      <p id={textId} className={long && !open ? "narrative__text narrative__text--clamped" : "narrative__text"}>
        {narrative.text}
      </p>
      <div className="narrative__foot">
        <NarrativeSource narrative={narrative} />
        {long ? (
          <button
            type="button"
            className="pick-card__more"
            aria-expanded={open}
            aria-controls={textId}
            aria-label={open ? `Show less of the ${ticker} narrative` : `Read more of the ${ticker} narrative`}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? "Show less" : "Read more"}
          </button>
        ) : null}
      </div>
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

function isNum(v: number | null | undefined): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/** The three levels a reader acts on first: invalidation, next target and the 1-day move. */
function KeyLevels({ pick, nextTarget }: { pick: Pick; nextTarget: number | null }) {
  const move = pick.expected_1d_move;
  const rule = pick.invalidation.rule ?? "";
  const hasInvalidation = isNum(pick.invalidation.level);
  if (!hasInvalidation && !isNum(nextTarget) && !isNum(move)) return <p className="levels levels--empty">No key levels computed</p>;
  return (
    <div className="pick-card__keys-wrap">
      <dl className="pick-card__keys" aria-label={`Key levels for ${pick.ticker}`}>
        {hasInvalidation ? (
          <div className="pick-card__key pick-card__key--invalidation">
            <dt>Invalidation</dt>
            <dd className="mono pick-card__key-value">{formatPrice(pick.invalidation.level)}</dd>
            {rule === "" ? null : <dd className="pick-card__key-note">{rule}</dd>}
          </div>
        ) : null}
        {isNum(nextTarget) ? (
          <div className="pick-card__key">
            <dt>Next target</dt>
            <dd className="mono pick-card__key-value">{formatPrice(nextTarget)}</dd>
          </div>
        ) : null}
        {isNum(move) ? (
          <div className="pick-card__key">
            <dt>
              Expected 1-day move<span aria-hidden="true">*</span>
            </dt>
            <dd className="mono pick-card__key-value">
              <span aria-hidden="true">{`\u00b1${formatPrice(move)}`}</span>
              <span className="sr-only">{`plus or minus ${formatPrice(move)}`}</span>
            </dd>
          </div>
        ) : null}
      </dl>
      {isNum(move) ? (
        <p className="pick-card__footnote">
          <span aria-hidden="true">* </span>14-day ATR, an estimate from recent volatility, not a forecast.
        </p>
      ) : null}
    </div>
  );
}

/** DESIGN C-19. One buy or sell pick; reading order follows the visual order. */
export function PickCard({ pick, name, groups, date }: Props) {
  const [showAll, setShowAll] = useState(false);
  const [showLevels, setShowLevels] = useState(false);
  const levelsId = useId();
  const levels = pick.levels ?? {};
  const shown = pickCardFactors(pick.top_factors, pick.side);
  const maxAbs = Math.max(0, ...shown.map((f) => Math.abs(f.contribution)));
  const flow = orderFlowLevel(pick.flags);
  const otherFlags = pick.flags.filter((f) => !HANDLED_FLAGS.has(f));
  const flip = flipWord(pick.supertrend.bars_since_flip);
  const caption = [`Supertrend ${dirWord(pick.supertrend.dir_d)} (daily)`, `${dirWord(pick.supertrend.dir_w)} (weekly)`, flip]
    .filter((p): p is string => p !== null)
    .join(", ");
  const confidence = Math.round(pick.confidence);
  const companyName = pick.name ?? name;
  const earnings = earningsDateText(pick.earnings_date, pick.days_to_earnings);
  const eventRisk = pick.event_risk || pick.flags.includes("event_risk");
  const band = bandLabel(pick.band, pick.side);
  const resistance = numbers(levels["resistance"]);
  const support = numbers(levels["support"]);
  const fib = fibLevels(levels["fib"]);
  const cloud = Array.isArray(levels["cloud_34_50"]) ? (levels["cloud_34_50"] as unknown[]).map(numberOrNull) : null;
  const hasFib = Object.values(fib ?? {}).some((v) => isNum(v));
  const hasCloud = cloud !== null && isNum(cloud[0]) && isNum(cloud[1]);
  const hasMoreLevels = resistance.length > 0 || support.length > 0 || hasFib || hasCloud;
  const hasFlags = eventRisk || flow !== null || (pick.regime !== null && pick.regime !== undefined && pick.regime !== "") || otherFlags.length > 0;

  return (
    <li className="pick-card-item">
      <article className={`pick-card pick-card--${pick.side}`} aria-label={`${pick.side === "buy" ? "Buy" : "Sell"} pick ${pick.rank}: ${pick.ticker}`}>
        <header className="pick-card__header">
          <span className="pick-card__rank mono">
            <span className="sr-only">Rank </span>
            {pick.rank}
          </span>
          <div className="pick-card__id">
            <Link to={`/ticker/${pick.ticker}`} className="pick-card__ticker mono">
              {pick.ticker}
            </Link>
            {companyName !== null && companyName !== undefined && companyName !== "" ? <span className="pick-card__name">{companyName}</span> : null}
          </div>
          <div className="pick-card__verdict">
            <Badge kind={pick.side} label={band} />
            <span className="pick-card__score-value mono">{formatScore(pick.display_score)}</span>
          </div>
        </header>
        <div className="pick-card__gauges">
          <ScoreBar score={pick.display_score} band={band} />
          <div className="pick-card__confidence">
            <p>Confidence {confidence} of 100</p>
            <span className="pick-card__meter" aria-hidden="true">
              <span style={{ width: `${Math.min(100, Math.max(0, confidence))}%` }} />
            </span>
          </div>
        </div>
        <div className="pick-card__trend">
          <TrendRibbon ribbon={pick.ribbon} barsSinceFlip={pick.supertrend.bars_since_flip} />
          <p className="pick-card__caption">{caption}</p>
        </div>
        <KeyLevels pick={pick} nextTarget={numberOrNull(levels["next_target"])} />
        <section aria-label={`Why ${pick.ticker}`} className="pick-card__why">
          <h3 className="pick-card__label">Top factors</h3>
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
        <NarrativeBlock narrative={pick.narrative} ticker={pick.ticker} />
        {hasFlags ? (
          <div className="pick-card__flags">
            {eventRisk ? <EventRiskFlag days={pick.days_to_earnings} /> : null}
            {flow !== null ? <DataQualityTag kind="order_flow" level={flow} /> : null}
            <RegimeBadge regime={pick.regime} />
            {otherFlags.map((f) => (
              <span key={f} className="chip">
                {f.replace(/_/g, " ")}
              </span>
            ))}
          </div>
        ) : null}
        <div className="pick-card__meta">
          {pick.days_on_list === null || pick.days_on_list === undefined ? null : (
            <p className="pick-card__days">Day {pick.days_on_list} on the list</p>
          )}
          {earnings === null ? null : <p className="pick-card__earnings">{earnings}</p>}
          {groups.map((g) => (
            <span key={g} className="chip chip--group">
              {g}
            </span>
          ))}
        </div>
        <footer className="pick-card__footer">
          {hasMoreLevels ? (
            <button
              type="button"
              className="pick-card__more"
              aria-expanded={showLevels}
              aria-controls={levelsId}
              aria-label={`All levels for ${pick.ticker}`}
              onClick={() => setShowLevels((v) => !v)}
            >
              <Glyph shape={showLevels ? "chevron-up" : "chevron-down"} />
              <span>All levels</span>
            </button>
          ) : null}
          <Link to={`/ticker/${pick.ticker}?date=${date}`} aria-label={`Details for ${pick.ticker}`} className="pick-card__details">
            Details
          </Link>
        </footer>
        {hasMoreLevels && showLevels ? (
          <div id={levelsId} className="pick-card__all-levels">
            <LevelList resistance={resistance} support={support} fib={fib} cloud3450={cloud} />
          </div>
        ) : null}
      </article>
    </li>
  );
}
