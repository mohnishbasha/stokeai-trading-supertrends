// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { UseQueryResult } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { BandBadge } from "../components/Badge";
import { Button } from "../components/Button";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Glyph, type Shape } from "../components/Glyph";
import { GroupChips } from "../components/GroupChips";
import { NearestMissLine } from "../components/NearestMissLine";
import { PickCard } from "../components/PickCard";
import { Skeleton } from "../components/Skeleton";
import { StaleBanner } from "../components/StaleBanner";
import { errorView, isNotFound } from "../lib/api/client";
import { useLatestRecommendations, useRankings, useRecommendations, useStatus, useWatchlist } from "../lib/api/hooks";
import type { Pick, RecommendationsResponse } from "../lib/api/types";
import { formatScore, pluralize } from "../lib/format";
import { isIsoDate } from "../lib/dates";
import { deriveStaleness } from "../lib/staleness";
import { NotFound } from "./NotFound";
import { Page } from "./page";
import "../styles/today.css";

export function Today() {
  return <TodayView query={useLatestRecommendations()} historical={false} />;
}

export function TodayForDate() {
  const { date = "" } = useParams();
  if (!isIsoDate(date)) return <NotFound />;
  return <HistoricalToday date={date} />;
}

function HistoricalToday({ date }: { date: string }) {
  return <TodayView query={useRecommendations(date)} historical />;
}

const MAX_BUYS = 3;
const MAX_SELLS = 2;

type Side = "buy" | "sell";
type Nearest = RecommendationsResponse["nearest_miss"]["buy"];

function SidePicks({ side, picks, nearest, date, names, groupsOf }: {
  side: Side;
  picks: readonly Pick[];
  nearest: Nearest;
  date: string;
  names: ReadonlyMap<string, string>;
  groupsOf: (ticker: string) => string[];
}) {
  const max = side === "buy" ? MAX_BUYS : MAX_SELLS;
  const label = side === "buy" ? "Buys" : "Sells";
  return (
    <section aria-label={label} className={`picks__side picks__side--${side}`}>
      <h2 className="picks__heading">
        <Glyph shape={side === "buy" ? "up" : "down"} />
        <span>{`Top ${side}s (${picks.length} of ${max})`}</span>
      </h2>
      {picks.length > 0 ? (
        <ul className="picks__list">
          {picks.map((pick) => (
            <PickCard key={pick.recommendation_id} pick={pick} name={names.get(pick.ticker)} groups={groupsOf(pick.ticker)} date={date} />
          ))}
        </ul>
      ) : null}
      <NearestMissLine side={side} count={picks.length} max={max} nearest={nearest} />
    </section>
  );
}

function regimeView(regime: string | null): { shape: Shape; word: string } | null {
  if (regime === null || regime === "") return null;
  if (regime === "risk_on") return { shape: "up", word: "Risk on" };
  if (regime === "risk_off") return { shape: "down", word: "Risk off" };
  if (regime === "mixed") return { shape: "bar", word: "Mixed" };
  const words = regime.replace(/_/g, " ");
  return { shape: "bar", word: words.charAt(0).toUpperCase() + words.slice(1) };
}

function utcStamp(iso: string | null): string | null {
  if (iso === null) return null;
  const at = new Date(iso);
  return Number.isNaN(at.getTime()) ? null : `${at.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/** DESIGN 9.1 header band. Run status comes from the payload; GET /status has no endpoint yet. */
function HeaderBand({ data }: { data: RecommendationsResponse }) {
  const regime = regimeView(data.market_regime);
  const published = utcStamp(data.published_at);
  const { version, hash } = data.config;
  const excluded = data.excluded;
  return (
    <section aria-label="Run summary" className="run-band">
      <p className="run-band__item">
        {regime === null ? (
          "Market regime: not available"
        ) : (
          <>
            <span>Market regime: </span>
            <Glyph shape={regime.shape} />
            <span>{regime.word}</span>
          </>
        )}
      </p>
      <p className="run-band__item">{published === null ? "Not published" : `Published ${published}`}</p>
      <p className="run-band__item mono">
        {`Config v${version ?? "unknown"}${hash === null || hash === undefined ? "" : ` ${hash.slice(0, 15)}`}`}
      </p>
      <p className="run-band__item">{`Data through ${data.date}`}</p>
      {excluded.length > 0 ? (
        <details className="run-band__item">
          <summary>{`${pluralize(excluded.length, "ticker")} excluded: stale or insufficient history`}</summary>
          <ul>
            {excluded.map((e) => (
              <li key={e.ticker}>{`${e.ticker}: ${e.reason.replace(/_/g, " ")}`}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}

const PICKED_WORD: Readonly<Record<string, string>> = { buy: "Published buy", sell: "Published sell", also_qualified: "Also qualified" };

/** A re-rank inside one group (GET /rankings?group=). The published picks are not touched. */
function GroupView({ slug, name, date, onClose }: { slug: string; name: string; date: string; onClose: () => void }) {
  const rankings = useRankings({ date, group: slug, limit: 50 });
  let body;
  if (rankings.isPending) {
    body = <Skeleton shape="block" height="8rem" label="Loading group ranking" />;
  } else if (rankings.isError) {
    body = <ErrorState title="Could not load the group ranking" {...errorView(rankings.error)} onRetry={() => void rankings.refetch()} retrying={rankings.isFetching} />;
  } else if (rankings.data.items.length === 0) {
    body = <EmptyState title="No scored tickers in this group" body="Nothing in this group was scored for this session." />;
  } else {
    body = (
      <ol className="group-view__list">
        {rankings.data.items.map((item) => (
          <li key={item.ticker} className="group-view__row">
            <span className="mono">{item.rank}</span>
            <Link to={`/ticker/${item.ticker}?date=${date}`} className="mono">
              {item.ticker}
            </Link>
            <BandBadge band={item.band} />
            <span className="mono">{formatScore(item.display_score)}</span>
            {item.picked === null ? null : <span className="chip">{PICKED_WORD[item.picked] ?? item.picked}</span>}
          </li>
        ))}
      </ol>
    );
  }
  return (
    <section aria-label={`Group view: ${name}`} className="group-view">
      <p>Showing a group view. Published picks for all tickers are unchanged.</p>
      <Button label="Show published picks" variant="secondary" onClick={onClose} />
      {body}
    </section>
  );
}

type ViewProps = { query: UseQueryResult<RecommendationsResponse>; historical: boolean };

function TodayView({ query, historical }: ViewProps) {
  const status = useStatus();
  const data = query.data;
  const watchlist = useWatchlist();
  const [group, setGroup] = useState<string | null>(null);
  const groups = watchlist.data?.groups ?? [];
  const names = new Map((watchlist.data?.items ?? []).flatMap((i) => (i.name === null ? [] : [[i.symbol, i.name] as const])));
  const groupsOf = (ticker: string) => groups.filter((g) => g.symbols.includes(ticker)).map((g) => g.name);
  const selected = groups.find((g) => g.slug === group);
  const staleness = deriveStaleness({ showing: data?.date ?? null, status: status.data, failed: status.isError });
  let body;
  if (query.isPending) {
    body = <Skeleton shape="block" height="12rem" label="Loading today's picks" />;
  } else if (query.isError && isNotFound(query.error)) {
    body = <EmptyState title="No published run yet" body="Picks appear here after the first daily run publishes." />;
  } else if (query.isError) {
    body = <ErrorState title="Could not load today's picks" {...errorView(query.error)} onRetry={() => void query.refetch()} retrying={query.isFetching} />;
  } else if (data === undefined) {
    body = null;
  } else if (data.buys.length === 0 && data.sells.length === 0) {
    body = <EmptyState title={`No picks for ${data.date}`} body="No ticker qualified as a buy or a sell for this session." />;
  } else {
    body =
      selected !== undefined ? (
        <GroupView slug={selected.slug} name={selected.name} date={data.date} onClose={() => setGroup(null)} />
      ) : (
        <>
          <SidePicks side="buy" picks={data.buys} nearest={data.nearest_miss.buy} date={data.date} names={names} groupsOf={groupsOf} />
          <SidePicks side="sell" picks={data.sells} nearest={data.nearest_miss.sell} date={data.date} names={names} groupsOf={groupsOf} />
        </>
      );
  }
  return (
    <Page title="Today" date={data?.date ?? null}>
      <StaleBanner staleness={staleness} />
      {data !== undefined ? <p className="asof mono">As of {data.date} close.</p> : null}
      {data !== undefined ? <HeaderBand data={data} /> : null}
      {data !== undefined && watchlist.data !== undefined ? (
        <GroupChips
          label="Filter picks by watchlist"
          groups={groups.map((g) => ({ slug: g.slug, name: g.name, count: g.symbols.length }))}
          total={watchlist.data.count}
          selected={selected?.slug ?? null}
          onChange={setGroup}
          emptyHint={
            <p>
              <span>No watchlists yet.</span> <Link to="/watchlist">Add a list on the Watchlist screen.</Link>
            </p>
          }
        />
      ) : null}
      {historical && data !== undefined ? (
        <p className="historical">
          Historical view: exactly what was published on {data.date}, with config version {data.config.version ?? "unknown"}.
        </p>
      ) : null}
      <section aria-label="Picks" aria-busy={query.isPending ? "true" : undefined} className="picks">
        {body}
      </section>
      <Disclaimer payloadDisclaimer={data?.disclaimer} />
    </Page>
  );
}
