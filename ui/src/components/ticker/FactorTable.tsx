// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Fragment, useId, useState } from "react";
import type { AnalysisResponse } from "../../lib/api/types";
import { factorGuideUrl, factorLabel } from "../../lib/factors";
import { formatScore, formatSigned, spokenSigned } from "../../lib/format";

type Factor = AnalysisResponse["factors"][number];

/** A signed number shown with its sign and read with the sign spelled out. */
function Signed({ value }: { value: number | null }) {
  return (
    <>
      <span aria-hidden="true">{formatSigned(value)}</span>
      <span className="sr-only">{spokenSigned(value)}</span>
    </>
  );
}

function FactorRow({ factor }: { factor: Factor }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const label = factorLabel(factor.id);
  const reasons = factor.reasons;
  return (
    <>
      <tr className={`factor-row factor-row--${factor.quality}`}>
        <th scope="row">
          {label}{" "}
          <a className="factor__help" href={factorGuideUrl(factor.id)} target="_blank" rel="noopener noreferrer" aria-label={`What ${label} means (user guide)`}>
            ?
          </a>
        </th>
        <td className="num mono">{factor.score === null ? "Not available" : formatScore(factor.score)}</td>
        <td className="num mono">{formatScore(factor.weight)}</td>
        <td className="num mono">
          <Signed value={factor.contribution} />
        </td>
        <td>{factor.quality}</td>
        <td>
          {reasons.length > 0 ? (
            <button type="button" className="factor-row__toggle" aria-expanded={open} aria-controls={id} onClick={() => setOpen((v) => !v)}>
              Reasons{" "}
              <span className="sr-only">for {label}</span>
            </button>
          ) : null}
        </td>
      </tr>
      {open ? (
        <tr className="factor-row__reasons" id={id}>
          <td colSpan={6}>
            <ul>
              {reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          </td>
        </tr>
      ) : null}
    </>
  );
}

type Props = { analysis: AnalysisResponse };

/** DESIGN 9.2 right rail: every factor with score, weight, contribution, quality and reasons. */
export function FactorTable({ analysis }: Props) {
  const factors = analysis.factors;
  return (
    <section aria-label="Factor table" className="card ticker-rail__section">
      <div className="factor-table__scroll" role="region" aria-label="Factors, scrollable" tabIndex={0}>
        <table className="ticker-table factor-table">
          <caption>Factors ({factors.length})</caption>
          <thead>
            <tr>
              <th scope="col">Factor</th>
              <th scope="col" className="num">
                Score
              </th>
              <th scope="col" className="num">
                Weight
              </th>
              <th scope="col" className="num">
                Contribution
              </th>
              <th scope="col">Quality</th>
              <th scope="col">
                <span className="sr-only">Reasons</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {factors.map((f) => (
              <Fragment key={f.id}>
                <FactorRow factor={f} />
              </Fragment>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Composite</th>
              <td colSpan={2} />
              <td className="num mono">
                <Signed value={analysis.composite} />
              </td>
              <td colSpan={2} />
            </tr>
            <tr>
              <th scope="row">Display score</th>
              <td colSpan={2} />
              <td className="num mono">{formatScore(analysis.display_score)} of 100</td>
              <td colSpan={2} />
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  );
}
