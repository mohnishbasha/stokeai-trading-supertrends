// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ComponentProps } from "react";
import type {
  BacktestDetailResponse,
  BacktestRulesResponse,
  TrackRecordStat,
} from "../lib/api/types";
import { formatInteger, formatPercent, formatSigned } from "../lib/format";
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
export function BacktestStatTile(
  props: Omit<ComponentProps<typeof StatTile>, "hypothetical">,
) {
  return <StatTile {...props} hypothetical />;
}

export function BacktestEquityCurve({
  points,
}: {
  points: BacktestDetailResponse["equity_curve"];
}) {
  return (
    <div className="backtest-figure">
      <BacktestLabel />
      <EquityCurve
        points={points}
        title="Backtest (hypothetical): equal weight the daily buys, hold 5 days, versus SPY"
      />
    </div>
  );
}

export function BacktestBandTable({
  stats,
  horizon,
}: {
  stats: readonly TrackRecordStat[];
  horizon: number;
}) {
  if (stats.length === 0) return null;
  return (
    <div className="backtest-figure">
      <BacktestLabel />
      <div className="tr__scroll">
        <table
          className="table"
          aria-label={`Backtest (hypothetical) by band at ${horizon} trading days`}
        >
          <caption className="tr__caption">
            Hypothetical backtest results by band at {horizon} trading days,
            versus SPY
          </caption>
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
                  {formatInteger(s.n)}{" "}
                  {s.small_sample ? (
                    <Badge kind="warn" label="Small sample" />
                  ) : null}
                </td>
                <td className="mono">
                  {s.n === 0 ? "n/a" : formatHitRate(s.hit_rate)}
                </td>
                <td className="mono">
                  {s.n === 0 ? "n/a" : formatExcess(s.mean_excess_pct)}
                </td>
                <td className="mono">
                  {s.n === 0 ? "n/a" : formatExcess(s.median_excess_pct)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function fixed(value: number | null | undefined, digits = 2): string {
  return formatSigned(value, digits).replace(/^\+/, "");
}

function pct(value: number | null | undefined): string {
  const text = formatSigned(value, 2);
  return text === "n/a" ? text : `${text}%`;
}

export function BacktestRulesTable({
  rules,
}: {
  rules: BacktestRulesResponse;
}) {
  if (rules.variants.length === 0) return null;
  return (
    <div className="backtest-figure">
      <BacktestLabel />
      <p className="tr__note">
        {rules.label}: {formatInteger(rules.signals)} buy signals replayed under
        each entry gate and exit rule, filled at the next open with no costs.{" "}
        {rules.disclaimer}
      </p>
      <div className="tr__scroll">
        <table
          className="table"
          aria-label="Entry and exit rules (hypothetical)"
        >
          <caption className="tr__caption">
            Hypothetical comparison of entry gates and exit rules, not real
            trading
          </caption>
          <thead>
            <tr>
              <th scope="col">Variant</th>
              <th scope="col">Trades</th>
              <th scope="col">Win rate</th>
              <th scope="col">Avg R</th>
              <th scope="col">Expectancy</th>
              <th scope="col">Profit factor</th>
              <th scope="col">Total return</th>
              <th scope="col">CAGR</th>
              <th scope="col">Max drawdown</th>
              <th scope="col">Avg hold (sessions)</th>
              <th scope="col">Stopped at a loss</th>
              <th scope="col">MFE captured</th>
              <th scope="col">Entry distance (ATR)</th>
            </tr>
          </thead>
          <tbody>
            {rules.variants.map((v) => (
              <tr key={v.variant}>
                <th scope="row" title={`${v.entry_rule} / ${v.exit_rule}`}>
                  {v.variant}{" "}
                  {v.baseline ? <Badge kind="info" label="Baseline" /> : null}
                </th>
                <td className="mono">{formatInteger(v.trades)}</td>
                <td className="mono">
                  {v.win_rate === null || v.win_rate === undefined
                    ? "n/a"
                    : formatPercent(v.win_rate * 100, 1)}
                </td>
                <td className="mono">{formatSigned(v.avg_r, 2)}</td>
                <td className="mono">{pct(v.expectancy_pct)}</td>
                <td className="mono">{fixed(v.profit_factor)}</td>
                <td className="mono">{pct(v.total_return_pct)}</td>
                <td className="mono">{pct(v.cagr_pct)}</td>
                <td className="mono">{pct(v.max_drawdown_pct)}</td>
                <td className="mono">{fixed(v.avg_hold_sessions, 1)}</td>
                <td className="mono">
                  {v.stopped_at_loss_pct === null ||
                  v.stopped_at_loss_pct === undefined
                    ? "n/a"
                    : formatPercent(v.stopped_at_loss_pct, 1)}
                </td>
                <td className="mono">
                  {v.mfe_captured === null || v.mfe_captured === undefined
                    ? "n/a"
                    : formatPercent(v.mfe_captured * 100, 1)}
                </td>
                <td className="mono">{fixed(v.avg_entry_distance_atr)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
