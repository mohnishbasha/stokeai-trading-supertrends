// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { BandBadge } from "../components/Badge";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { EventRiskFlag } from "../components/EventRisk";
import { Glyph } from "../components/Glyph";
import { LevelList } from "../components/LevelList";
import { NarrativeSource } from "../components/NarrativeSource";
import { RegimeBadge } from "../components/RegimeBadge";
import { Skeleton } from "../components/Skeleton";
import { Tabs } from "../components/Tabs";
import { SignalsTab } from "../components/ticker/SignalsTab";
import { TickerReview } from "../components/TickerReview";
import { StaleBanner } from "../components/StaleBanner";
import { TrendRibbon } from "../components/TrendRibbon";
import { FactorTable } from "../components/ticker/FactorTable";
import { PriceChart, type Timeframe } from "../components/ticker/PriceChart";
import {
  FundamentalsSummary,
  RegimePanel,
} from "../components/ticker/RailPanels";
import { ScoreHistory } from "../components/ticker/ScoreHistory";
import { errorView } from "../lib/api/client";
import {
  useRecommendations,
  useStatus,
  useTickerAnalysis,
  useTickerBars,
} from "../lib/api/hooks";
import type { AnalysisResponse, BarsResponse, Pick } from "../lib/api/types";
import { isIsoDate } from "../lib/dates";
import { researchLinks } from "../lib/research";
import { humanize } from "../lib/factors";
import { formatInteger, formatScore } from "../lib/format";
import { deriveStaleness } from "../lib/staleness";
import "../styles/signals.css";
import "../styles/ticker.css";
import { Page } from "./page";

const TICKER_TABS = [
  { id: "overview", label: "Overview" },
  { id: "signals", label: "Signals" },
] as const;
type TickerTab = (typeof TICKER_TABS)[number]["id"];

/** Watchlist symbols: a letter, then letters, digits, dots, or dashes (BRK.B, BF-B). */
const SYMBOL = /^[A-Z][A-Z0-9.-]{0,9}$/;

function direction(dir: number | null | undefined): string {
  if (dir === 1) return "Up";
  if (dir === -1) return "Down";
  return "n/a";
}

function supertrendLine(a: AnalysisResponse): string {
  const st = a.supertrend;
  const flip =
    typeof st.bars_since_flip === "number"
      ? `, flipped ${formatInteger(st.bars_since_flip)} bars ago`
      : "";
  return `Supertrend: ${direction(st.dir_d)} daily, ${direction(st.dir_w)} weekly${flip}`;
}

function pickText(pick: Pick | undefined, a: AnalysisResponse): string {
  if (a.picked === null) return "Not a published pick on this date.";
  const side = a.picked.side === "buy" ? "Buy" : "Sell";
  const days = pick?.days_on_list;
  return typeof days === "number"
    ? `${side} (day ${formatInteger(days)} on the list)`
    : `${side} pick, rank ${formatInteger(a.picked.rank)}`;
}

function prices(resp: BarsResponse | undefined, key: string): number[] {
  return (resp?.overlays[key] ?? [])
    .map((r) => r["price"])
    .filter((p): p is number => typeof p === "number" && Number.isFinite(p));
}

function fibLevels(resp: BarsResponse | undefined): Record<string, number> {
  const out: Record<string, number> = {};
  for (const r of resp?.overlays["fibonacci"] ?? []) {
    const ratio = r["ratio"];
    const price = r["price"];
    if (typeof ratio === "number" && typeof price === "number")
      out[String(Math.round(ratio * 1000) / 10)] = price;
  }
  return out;
}

/** PRD FR-733. Outbound links to third-party research; each opens in a new tab. */
function ResearchLinks({ symbol }: { symbol: string }) {
  return (
    <section aria-label="Research elsewhere" className="card ticker-research">
      <h2>Research elsewhere</h2>
      <ul className="ticker-research__links">
        {researchLinks(symbol).map((link) => (
          <li key={link.id}>
            <a href={link.href} target="_blank" rel="noopener noreferrer">
              <span>{`${link.label}: ${symbol}`}</span>
              <Glyph shape="external" />{" "}
              <span className="sr-only">(opens in a new tab)</span>
            </a>
          </li>
        ))}
      </ul>
      <p className="ticker-research__note">
        Third-party sites. Super Trends does not control their content or data.
      </p>
    </section>
  );
}

/** Company name and listing exchange (FR-1527). Display only. */
function Identity({
  name,
  exchange,
}: {
  name: string | null;
  exchange: string | null | undefined;
}) {
  if (name === null && (exchange === null || exchange === undefined))
    return null;
  return (
    <p className="ticker-summary__name">
      {name}
      {exchange === null || exchange === undefined ? null : (
        <span className="ticker-summary__exchange">
          {name === null ? `Listed on ${exchange}` : ` · Listed on ${exchange}`}
        </span>
      )}
    </p>
  );
}

function Summary({
  analysis,
  pick,
}: {
  analysis: AnalysisResponse;
  pick: Pick | undefined;
}) {
  return (
    <section aria-label="Summary" className="card ticker-summary">
      <Identity name={analysis.name} exchange={analysis.exchange} />
      <p className="ticker-summary__pick">{pickText(pick, analysis)}</p>
      <p className="ticker-summary__score">
        Score{" "}
        <span className="mono">{formatScore(analysis.display_score)}</span>{" "}
        <BandBadge band={analysis.band} />
        {analysis.confidence === null ? null : (
          <span className="ticker-summary__confidence">
            Confidence {formatInteger(analysis.confidence)}
          </span>
        )}
      </p>
      <p className="ticker-summary__trend">{supertrendLine(analysis)}</p>
      <p className="ticker-summary__flags">
        <RegimeBadge regime={analysis.regime} />
        {analysis.event_risk ? (
          <EventRiskFlag days={analysis.days_to_earnings} />
        ) : null}
      </p>
      <TrendRibbon
        ribbon={analysis.ribbon}
        barsSinceFlip={analysis.supertrend.bars_since_flip}
      />
      {analysis.narrative === null ? null : (
        <div className="narrative">
          <p>{analysis.narrative.text}</p>
          <NarrativeSource narrative={analysis.narrative} />
        </div>
      )}
    </section>
  );
}

function InvalidSymbol({ symbol }: { symbol: string }) {
  return (
    <Page title={symbol} date={null}>
      <div role="status" className="empty">
        <p className="empty__title">Ticker not found</p>
        <p>{symbol} is not on the watchlist and has no stored analysis.</p>
        <p className="ticker-notfound__links">
          <Link to="/watchlist">Go to Watchlist</Link>{" "}
          <Link to="/">Back to Today</Link>
        </p>
      </div>
    </Page>
  );
}

export function Ticker() {
  const symbol = (useParams().symbol ?? "").toUpperCase();
  if (!SYMBOL.test(symbol)) return <InvalidSymbol symbol={symbol} />;
  return <TickerView symbol={symbol} />;
}

function TickerView({ symbol }: { symbol: string }) {
  const [params, setParams] = useSearchParams();
  const tab: TickerTab =
    params.get("tab") === "signals" ? "signals" : "overview";
  const selectTab = (next: TickerTab) => {
    const copy = new URLSearchParams(params);
    if (next === "signals") copy.set("tab", "signals");
    else copy.delete("tab");
    setParams(copy, { replace: true });
  };
  const rawDate = params.get("date") ?? "";
  const date = isIsoDate(rawDate) ? rawDate : undefined;
  const [tf, setTf] = useState<Timeframe>("1d");
  const query = useTickerAnalysis(symbol, date);
  const bars = useTickerBars(
    symbol,
    date === undefined ? { tf } : { tf, to: date },
  );
  const analysis = query.data;
  const picked = analysis?.picked ?? null;
  const recs = useRecommendations(
    picked === null || analysis === undefined ? "" : analysis.date,
  );
  const pick =
    picked === null
      ? undefined
      : [...(recs.data?.buys ?? []), ...(recs.data?.sells ?? [])].find(
          (p) => p.recommendation_id === picked.recommendation_id,
        );
  const invalidation =
    typeof pick?.invalidation.level === "number"
      ? pick.invalidation.level
      : null;
  const status = useStatus();
  const staleness = deriveStaleness({
    showing: analysis?.date ?? null,
    status: status.data,
    failed: status.isError,
  });

  let head;
  let rail = null;
  if (query.isPending) {
    head = <Skeleton shape="block" height="8rem" label={`Loading ${symbol}`} />;
  } else if (query.isError) {
    head = (
      <ErrorState
        title={`Could not load the analysis for ${symbol}`}
        {...errorView(query.error)}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else if (analysis === undefined) {
    head = null;
  } else if (analysis.status !== "scored") {
    head = (
      <EmptyState
        title={`Not scored for ${analysis.date}`}
        body={`Excluded: ${humanize(analysis.exclusion_reason).toLowerCase() || "unknown reason"}.`}
      />
    );
  } else {
    head = <Summary analysis={analysis} pick={pick} />;
    rail = (
      <aside className="ticker-rail" aria-label="Score breakdown">
        <FactorTable analysis={analysis} />
        <RegimePanel analysis={analysis} />
        <FundamentalsSummary analysis={analysis} />
      </aside>
    );
  }

  const bresp = bars.data;
  return (
    <Page title={symbol} date={analysis?.date ?? null}>
      <Tabs
        label={`${symbol} sections`}
        tabs={TICKER_TABS}
        value={tab}
        onChange={selectTab}
        idBase="ticker"
      />
      <div
        role="tabpanel"
        id="ticker-panel"
        aria-labelledby={`ticker-tab-${tab}`}
        className="ticker-panel"
      >
        {tab === "signals" ? (
          <SignalsTab symbol={symbol} />
        ) : (
          <>
            <StaleBanner staleness={staleness} />
            {head}
            <div className="ticker-layout">
              <div className="ticker-main">
                <PriceChart
                  symbol={symbol}
                  query={bars}
                  tf={tf}
                  onTimeframe={setTf}
                  invalidation={invalidation}
                />
                <section aria-label="Key levels" className="card ticker-levels">
                  <h2>Key levels</h2>
                  <LevelList
                    loading={bars.isPending && analysis === undefined}
                    invalidation={
                      pick === undefined
                        ? null
                        : {
                            level: pick.invalidation.level,
                            rule: pick.invalidation.rule,
                          }
                    }
                    expected1dMove={analysis?.expected_1d_move}
                    resistance={prices(bresp, "resistance")}
                    support={prices(bresp, "support")}
                    fib={fibLevels(bresp)}
                    cloud3450={
                      analysis === undefined
                        ? null
                        : [analysis.ripster.c3_bot, analysis.ripster.c3_top]
                    }
                  />
                </section>
              </div>
              {rail}
            </div>
            {query.isSuccess ? <TickerReview symbol={symbol} /> : null}
            <ResearchLinks symbol={symbol} />
            {query.isSuccess ? <ScoreHistory symbol={symbol} /> : null}
            <Disclaimer payloadDisclaimer={analysis?.disclaimer} />
          </>
        )}
      </div>
    </Page>
  );
}
