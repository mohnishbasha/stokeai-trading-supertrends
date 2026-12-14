// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import {
  BacktestBandTable,
  BacktestEquityCurve,
  BacktestRulesTable,
} from "../components/BacktestFigures";
import { BacktestLabel } from "../components/BacktestLabel";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Skeleton } from "../components/Skeleton";
import { errorView } from "../lib/api/client";
import { useBacktest, useBacktestRules, useBacktests } from "../lib/api/hooks";
import type { BacktestDetailResponse } from "../lib/api/types";
import { formatDate, formatInteger } from "../lib/format";
import { bandStats, shortHash, type View } from "../lib/trackRecord";
import { SideTiles } from "./TrackRecordTiles";

type Props = { view: View; update: (patch: Partial<View>) => void };

/** The "Backtest (hypothetical)" tab: reads /api/v1/backtests only, never the real picks. */
export function BacktestPanel({ view, update }: Props) {
  const list = useBacktests();
  const items = list.data?.items ?? [];
  const selected =
    view.backtest !== "" && items.some((i) => i.id === view.backtest)
      ? view.backtest
      : (items[0]?.id ?? null);
  const detail = useBacktest(selected);

  if (list.isPending)
    return <Skeleton shape="table-row" label="Loading the backtests" />;
  if (list.isError) {
    return (
      <ErrorState
        title="Could not load the backtests"
        {...errorView(list.error)}
        onRetry={() => void list.refetch()}
        retrying={list.isFetching}
      />
    );
  }
  return (
    <section aria-label="Backtest (hypothetical)" className="tr__backtest">
      <BacktestLabel />
      {items.length === 0 ? (
        <EmptyState
          title="No backtests yet"
          body="Backtests are started from the command line with supertrends backtest. Any result shown here is hypothetical."
        />
      ) : (
        <>
          <label className="tr__field">
            <span>Backtest</span>
            <select
              value={selected ?? ""}
              onChange={(e) => update({ backtest: e.target.value })}
            >
              {items.map((i) => (
                <option key={i.id} value={i.id}>
                  {formatDate(i.from_date)} to {formatDate(i.to_date)},{" "}
                  {formatInteger(i.tickers)} tickers, {i.state}, config{" "}
                  {shortHash(i.config_hash)}
                </option>
              ))}
            </select>
          </label>
          {detail.isPending ? (
            <Skeleton shape="table-row" label="Loading the backtest" />
          ) : detail.isError ? (
            <ErrorState
              title="Could not load the backtest"
              {...errorView(detail.error)}
              onRetry={() => void detail.refetch()}
              retrying={detail.isFetching}
            />
          ) : detail.data === undefined ? null : (
            <BacktestResult detail={detail.data} horizon={view.horizon} />
          )}
        </>
      )}
    </section>
  );
}

function BacktestResult({
  detail,
  horizon,
}: {
  detail: BacktestDetailResponse;
  horizon: number;
}) {
  const bands = bandStats(detail.stats, horizon);
  const rules = useBacktestRules(detail.id);
  return (
    <>
      <p className="tr__note">
        Hypothetical backtest of {formatInteger(detail.picks_count)} picks from{" "}
        {formatDate(detail.from_date)} to {formatDate(detail.to_date)}, config{" "}
        {shortHash(detail.config.hash)}.
      </p>
      <SideTiles
        stats={detail.stats}
        side="buy"
        horizon={horizon}
        hypothetical
      />
      <SideTiles
        stats={detail.stats}
        side="sell"
        horizon={horizon}
        hypothetical
      />
      <BacktestBandTable stats={bands} horizon={horizon} />
      <BacktestEquityCurve points={detail.equity_curve} />
      {rules.data === undefined ? null : (
        <BacktestRulesTable rules={rules.data} />
      )}
    </>
  );
}
