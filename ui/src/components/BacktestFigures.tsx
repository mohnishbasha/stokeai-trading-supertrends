// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ComponentProps } from "react";
import type { BacktestDetailResponse, TrackRecordStat } from "../lib/api/types";
import { formatInteger } from "../lib/format";
import { formatExcess, formatHitRate } from "../lib/trackRecord";
import { Badge } from "./Badge";
import { BacktestLabel } from "./BacktestLabel";
import { EquityCurve } from "./EquityCurve";
import { StatTile } from "./StatTile";

/**
 * Every backtest figure on the Track Record screen is one of the components in this file, and
 * each one prints the word "hypothetical" itself, so a figure cannot be rendered without it
 * (FR-709, S6-T04). BacktestFigures.test.tsx asserts it for each component.
 */
export function BacktestStatTile(props: Omit<ComponentProps<typeof StatTile>, "hypothetical">) {
  return <StatTile {...props} hypothetical />;
}

export function BacktestEquityCurve({ points }: { points: BacktestDetailResponse["equity_curve"] }) {
  return (
    <div className="backtest-figure">
      <BacktestLabel />
      <EquityCurve points={points} title="Backtest (hypothetical): equal weight the daily buys, hold 5 days, versus SPY" />
    </div>
  );
}

export function BacktestBandTable({ stats, horizon }: { stats: readonly TrackRecordStat[]; horizon: number }) {
  if (stats.length === 0) return null;
  return (
    <div className="backtest-figure">
      <BacktestLabel />
      <div className="tr__scroll">
        <table className="table" aria-label={`Backtest (hypothetical) by band at ${horizon} trading days`}>
          <caption className="tr__caption">Hypothetical backtest results by band at {horizon} trading days, versus SPY</caption>
          <thead>
            <tr>
              <th scope="col">Band</th>
              <th scope="col">Side</th>
              <th scope="col">n</th>
              <th scope="col">Hit rate (hypothetical)</th>
              <th scope="col">Mean excess (hypothetical)</th>
              <th scope="col">Median excess (hypothetical)</th>
            </tr>
          </thead>
          <tbody>
            {stats.map((s) => (
              <tr key={`${s.side}:${s.band}`}>
                <td>{s.band}</td>
                <td>{s.side}</td>
                <td className="mono">
                  {formatInteger(s.n)} {s.small_sample ? <Badge kind="warn" label="Small sample" /> : null}
                </td>
                <td className="mono">{s.n === 0 ? "n/a" : formatHitRate(s.hit_rate)}</td>
                <td className="mono">{s.n === 0 ? "n/a" : formatExcess(s.mean_excess_pct)}</td>
                <td className="mono">{s.n === 0 ? "n/a" : formatExcess(s.median_excess_pct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
