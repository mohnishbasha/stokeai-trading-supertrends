// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { UseQueryResult } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import { BandBadge } from "../components/Badge";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { StaleBanner } from "../components/StaleBanner";
import { errorView, isNotFound } from "../lib/api/client";
import { useLatestRecommendations, useRecommendations, useRuns } from "../lib/api/hooks";
import type { Pick, RecommendationsResponse } from "../lib/api/types";
import { formatScore } from "../lib/format";
import { isIsoDate } from "../lib/dates";
import { deriveStaleness } from "../lib/staleness";
import { NotFound } from "./NotFound";
import { Page } from "./page";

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

function PickList({ label, picks }: { label: string; picks: readonly Pick[] }) {
  return (
    <section aria-label={label} className="picks__side">
      <h2>{label}</h2>
      <ul className="picks__list">
        {picks.map((pick) => (
          <li key={pick.recommendation_id} className="card pick">
            <Link to={`/ticker/${pick.ticker}`} className="pick__ticker mono">
              {pick.ticker}
            </Link>
            <span className="pick__score mono">{formatScore(pick.display_score)}</span>
            <BandBadge band={pick.band} />
          </li>
        ))}
      </ul>
    </section>
  );
}

type ViewProps = { query: UseQueryResult<RecommendationsResponse>; historical: boolean };

function TodayView({ query, historical }: ViewProps) {
  const runs = useRuns();
  const data = query.data;
  const staleness = deriveStaleness({ showing: data?.date ?? null, runs: runs.data?.items, failed: runs.isError });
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
    body = (
      <>
        <PickList label="Buys" picks={data.buys} />
        <PickList label="Sells" picks={data.sells} />
      </>
    );
  }
  return (
    <Page title="Today" date={data?.date ?? null}>
      <StaleBanner staleness={staleness} />
      {data !== undefined ? <p className="asof mono">As of {data.date} close.</p> : null}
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
