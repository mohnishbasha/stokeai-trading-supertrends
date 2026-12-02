// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { errorView } from "../../lib/api/client";
import { useTickerHistory } from "../../lib/api/hooks";
import type { TickerHistoryResponse } from "../../lib/api/types";
import { formatDate, formatInteger, formatScore } from "../../lib/format";
import { BandBadge } from "../Badge";
import { ErrorState } from "../ErrorState";
import { Skeleton } from "../Skeleton";

type HistoryPick = TickerHistoryResponse["picks"][number];

function pickLabel(pick: HistoryPick | undefined): string {
  if (pick === undefined) return "Not picked";
  return `Pick: ${pick.side}, rank ${formatInteger(pick.rank)}`;
}

/** The ticker's stored scores, newest first, with the days it was a published pick (FR-804). */
export function ScoreHistory({ symbol }: { symbol: string }) {
  const query = useTickerHistory(symbol);
  const picks = new Map<string, HistoryPick>();
  for (const p of query.data?.picks ?? []) if (!picks.has(p.date)) picks.set(p.date, p);
  let body;
  if (query.isPending) {
    body = <Skeleton shape="table-row" label={`Loading score history for ${symbol}`} />;
  } else if (query.isError) {
    body = (
      <ErrorState
        title={`Could not load the score history for ${symbol}`}
        {...errorView(query.error)}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else if (query.data.scores.length === 0) {
    body = <p>No score history for {symbol} yet. Scores appear after the first published run that includes it.</p>;
  } else {
    body = (
      <table className="ticker-table">
        <caption>Score history for {symbol}, newest first</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col" className="num">
              Score
            </th>
            <th scope="col">Band</th>
            <th scope="col">Pick</th>
          </tr>
        </thead>
        <tbody>
          {query.data.scores.map((s) => (
            <tr key={s.run_id}>
              <th scope="row">{formatDate(s.date)}</th>
              <td className="num mono">{s.display_score === null ? "Not scored" : formatScore(s.display_score)}</td>
              <td>{s.status === "excluded" ? "Excluded" : <BandBadge band={s.band} />}</td>
              <td>{pickLabel(picks.get(s.date))}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  return (
    <section aria-label="Score history" className="card ticker-rail__section">
      <h2>Score history</h2>
      {body}
    </section>
  );
}
