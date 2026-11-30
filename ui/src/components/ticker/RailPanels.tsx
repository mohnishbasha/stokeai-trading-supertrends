// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, useState } from "react";
import type { AnalysisResponse } from "../../lib/api/types";
import { factorLabel, humanize } from "../../lib/factors";
import { formatScore } from "../../lib/format";
import { earningsCountdownText, regimeLabel, weightRows } from "../../lib/regime";
import { RegimeBadge } from "../RegimeBadge";

type Props = { analysis: AnalysisResponse };

function adjustmentText(adjustments: readonly unknown[]): string {
  const words = adjustments.filter((a): a is string => typeof a === "string" && a !== "");
  return words.length === 0 ? "No weight adjustments fired." : `Weights adjusted: ${words.join(", ")}.`;
}

/** Regime, market regime and the weight adjustments that fired, with weights before and after. */
export function RegimePanel({ analysis }: Props) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const regime = regimeLabel(analysis.regime);
  const market = humanize(analysis.market_regime);
  const rows = weightRows(analysis.factors);
  return (
    <section aria-label="Regime" className="card ticker-rail__section">
      <h2>Regime</h2>
      {regime === "" && market === "" ? (
        <p>No regime data for this date</p>
      ) : (
        <p>
          {regime === "" ? "Ticker regime n/a" : <RegimeBadge regime={analysis.regime} />}. Market: {market === "" ? "n/a" : market}
        </p>
      )}
      <p>{adjustmentText(analysis.adjustments)}</p>
      {rows.length > 0 ? (
        <>
          <button type="button" className="disclosure" aria-expanded={open} aria-controls={id} onClick={() => setOpen((v) => !v)}>
            Show base vs adjusted weights
          </button>
          {open ? (
            <table id={id} className="ticker-table">
              <caption>Base and adjusted weights</caption>
              <thead>
                <tr>
                  <th scope="col">Factor</th>
                  <th scope="col" className="num">
                    Base
                  </th>
                  <th scope="col" className="num">
                    Adjusted
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} data-changed={r.changed ? "true" : "false"}>
                    <th scope="row">{factorLabel(r.id)}</th>
                    <td className="num mono">{formatScore(r.base)}</td>
                    <td className="num mono">
                      {formatScore(r.adjusted)}
                      {r.changed ? <span className="sr-only"> (changed)</span> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

export const FUNDAMENTALS_UNAVAILABLE =
  "No fundamentals for this ticker. Its weight was redistributed across the other factors.";

/**
 * The fundamentals factor as scored: score, quality, the earnings countdown and the stored
 * sub-score evidence (`analysis.fundamentals`, point-in-time as of the run).
 */
export function FundamentalsSummary({ analysis }: Props) {
  const f = analysis.factors.find((x) => x.id === "fundamentals");
  const missing = f === undefined || f.score === null || f.quality === "missing";
  const countdown = earningsCountdownText(analysis.days_to_earnings);
  const items = analysis.fundamentals?.items ?? [];
  return (
    <section aria-label="Fundamentals" className="card ticker-rail__section">
      <h2>Fundamentals</h2>
      {missing ? (
        <p>{FUNDAMENTALS_UNAVAILABLE}</p>
      ) : (
        <>
          <p>
            Fundamentals score {formatScore(f.score)}, quality {f.quality}
          </p>
          {items.length > 0 ? (
            <ul className="fundamentals-items">
              {items.map((i) => (
                <li key={i.name}>{i.reason}</li>
              ))}
            </ul>
          ) : f.reasons.length > 0 ? (
            <ul>
              {f.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          ) : null}
        </>
      )}
      {countdown === null ? null : <p className="ticker-earnings">{countdown}</p>}
    </section>
  );
}

/** GET /tickers/{symbol}/history is specified (ARCHITECTURE 6.1) but not served yet. */
export function ScoreHistory({ symbol }: { symbol: string }) {
  return (
    <section aria-label="Score history" className="card ticker-rail__section">
      <h2>Score history</h2>
      <p>Score history for {symbol} is not available yet. The API does not serve the history endpoint in this release.</p>
    </section>
  );
}
