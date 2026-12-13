// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useScoringReview } from "../lib/api/hooks";
import { formatInteger } from "../lib/format";
import "../styles/trackrecord.css";

/** Advisory scoring suggestions (ADR-138). Read only: nothing here applies a change. Failures render nothing. */
export function ScoringReview() {
  const query = useScoringReview();
  const data = query.data;
  if (data === undefined) return null;
  if (!data.enabled && data.suggestions.length === 0 && data.summary === null) return null;
  return (
    <section aria-label="Scoring suggestions (advisory)" className="tr__section review">
      <h3 className="tr__h3">Scoring suggestions (advisory)</h3>
      <p className="review__advisory">{data.advisory}</p>
      {data.summary === null ? null : <p>{data.summary}</p>}
      {data.suggestions.length === 0 ? (
        <p className="review__meta">No scoring suggestions yet.</p>
      ) : (
        <ul className="review__suggestions">
          {data.suggestions.map((s) => (
            <li key={s.path}>
              <code className="mono">{`${s.path}: ${s.current} → ${s.suggested}`}</code>
              <span>{s.reason}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="review__meta">
        {data.measured === null ? "" : `Measured picks: ${formatInteger(data.measured)}. `}
        {data.scoring_version === null ? "" : `Reviewed scoring version: ${data.scoring_version}. `}
        {`Current scoring version: ${data.current_scoring_version}.`}
      </p>
      <p className="review__adopt">{data.adopt}</p>
    </section>
  );
}
