// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link } from "react-router";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { errorView } from "../lib/api/client";
import { useWatchlist } from "../lib/api/hooks";
import { formatInteger } from "../lib/format";
import { Page } from "./page";

export function Watchlist() {
  const query = useWatchlist();
  const data = query.data;
  let body;
  if (query.isPending) {
    body = <Skeleton shape="table-row" label="Loading the watchlist" />;
  } else if (query.isError) {
    body = <ErrorState title="Could not load the watchlist" {...errorView(query.error)} onRetry={() => void query.refetch()} retrying={query.isFetching} />;
  } else if (data === undefined) {
    body = null;
  } else if (data.items.length === 0) {
    body = <EmptyState title="Your watchlist is empty" body="Add a ticker to start scoring it in the daily run." />;
  } else {
    body = (
      <>
        <p className="mono">
          {formatInteger(data.count)} of {formatInteger(data.max)} tickers
        </p>
        <ul className="watchlist">
          {data.items.map((item) => (
            <li key={item.symbol}>
              <Link to={`/ticker/${item.symbol}`} className="mono">
                {item.symbol}
              </Link>{" "}
              <span>{item.name}</span>
            </li>
          ))}
        </ul>
      </>
    );
  }
  return (
    <Page title="Watchlist">
      {body}
      <Disclaimer variant="short" />
    </Page>
  );
}
