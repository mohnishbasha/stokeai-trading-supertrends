// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useParams } from "react-router";
import { BandBadge } from "../components/Badge";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { errorView } from "../lib/api/client";
import { useTickerAnalysis } from "../lib/api/hooks";
import { formatScore } from "../lib/format";
import { Page } from "./page";

export function Ticker() {
  const symbol = (useParams().symbol ?? "").toUpperCase();
  const query = useTickerAnalysis(symbol);
  const data = query.data;
  let body;
  if (query.isPending) {
    body = <Skeleton shape="block" height="20rem" label={`Loading ${symbol}`} />;
  } else if (query.isError) {
    body = (
      <ErrorState
        title={`Could not load the analysis for ${symbol}`}
        {...errorView(query.error)}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else if (data === undefined) {
    body = null;
  } else if (data.status !== "scored") {
    body = <EmptyState title={`Not scored for ${data.date}`} body={`Reason: ${data.exclusion_reason ?? "unknown"}.`} />;
  } else {
    body = (
      <section aria-label="Score" className="card">
        <span className="mono">{formatScore(data.display_score)}</span> <BandBadge band={data.band} />
      </section>
    );
  }
  return (
    <Page title={symbol} date={data?.date ?? null}>
      {data !== undefined ? <p className="asof mono">As of {data.date} close.</p> : null}
      {body}
      <Disclaimer payloadDisclaimer={data?.disclaimer} />
    </Page>
  );
}
