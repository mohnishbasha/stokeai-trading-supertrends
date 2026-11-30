// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, useState } from "react";
import type { AnalysisResponse } from "../../lib/api/types";
import { factorLabel, humanize } from "../../lib/factors";
import { formatScore } from "../../lib/format";

type Props = { analysis: AnalysisResponse };

function adjustmentText(adjustments: readonly unknown[]): string {
  const words = adjustments.filter((a): a is string => typeof a === "string" && a !== "");
  return words.length === 0 ? "No weight adjustments fired." : `Weights adjusted: ${words.join(", ")}.`;
}

/** Regime, market regime and the weight adjustments that fired, with base vs adjusted weights. */
export function RegimePanel({ analysis }: Props) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const regime = humanize(analysis.regime);
  const market = humanize(analysis.market_regime);
  return (
    <section aria-label="Regime" className="card ticker-rail__section">
      <h2>Regime</h2>
      {regime === "" && market === "" ? (
        <p>No regime data for this date</p>
      ) : (
        <p>
          {regime === "" ? "Ticker regime n/a" : regime}. Market: {market === "" ? "n/a" : market}
        </p>
      )}
      <p>{adjustmentText(analysis.adjustments)}</p>
      {analysis.factors.length > 0 ? (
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
                {analysis.factors.map((f) => (
                  <tr key={f.id}>
                    <th scope="row">{factorLabel(f.id)}</th>
                    <td className="num mono">{formatScore(f.base_weight)}</td>
                    <td className="num mono">{formatScore(f.weight)}</td>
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
 * The fundamentals factor as scored. The analysis payload carries no fundamentals snapshot or
 * known-at date yet, so this shows the factor's score, quality and reasons.
 */
export function FundamentalsSummary({ analysis }: Props) {
  const f = analysis.factors.find((x) => x.id === "fundamentals");
  const missing = f === undefined || f.score === null || f.quality === "missing";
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
          {f.reasons.length > 0 ? (
            <ul>
              {f.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          ) : null}
        </>
      )}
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
