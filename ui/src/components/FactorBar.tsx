// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, useState } from "react";
import { factorGuideUrl } from "../lib/factors";
import { formatScore, formatSigned, spokenSigned } from "../lib/format";
import { Glyph } from "./Glyph";
import { Skeleton } from "./Skeleton";

type Props = {
  factorId: string;
  label: string;
  contribution: number;
  score: number | null;
  weight: number | null;
  quality: string;
  reasons: readonly string[];
  /** The largest absolute contribution in the same card; bars scale to it. */
  maxAbs: number;
  loading?: boolean;
};

/** DESIGN C-06. A bar centered on zero, the signed value printed, the sign spoken in words. */
export function FactorBar({ factorId, label, contribution, score, weight, quality, reasons, maxAbs, loading = false }: Props) {
  const panelId = useId();
  const [open, setOpen] = useState(false);
  if (loading) {
    return (
      <li className="factor" data-factor={factorId}>
        <Skeleton shape="line" />
      </li>
    );
  }
  const missing = quality === "missing";
  const positive = contribution >= 0;
  const half = maxAbs > 0 ? Math.min(50, (Math.abs(contribution) / maxAbs) * 50) : 0;
  const spoken = missing
    ? `${label}, not available, weight 0`
    : `${label}, contribution ${spokenSigned(contribution)}, score ${formatScore(score)}, weight ${formatScore(weight)}`;
  const tag = quality === "degraded" ? "degraded" : quality === "daily_estimate" ? "daily estimate" : null;

  return (
    <li className="factor" data-factor={factorId}>
      <div className="factor__row">
        <span className="factor__label" aria-hidden="true">
          {label}
          {tag !== null ? <span className="factor__tag">{tag}</span> : null}
        </span>
        <a className="factor__help" href={factorGuideUrl(factorId)} target="_blank" rel="noopener noreferrer" aria-label={`What ${label} means (user guide)`}>
          ?
        </a>
        <span className="factor__bar" aria-hidden="true">
          <span className="factor__axis" />
          {missing ? null : (
            <span
              className={`factor__fill factor__fill--${positive ? "pos" : "neg"}`}
              style={{ width: `${half}%` }}
            />
          )}
        </span>
        <span className="factor__value mono" aria-hidden="true">
          {missing ? "Not available" : formatSigned(contribution)}
        </span>
        <span className="sr-only">{spoken}</span>
        {reasons.length > 0 ? (
          <button
            type="button"
            className="factor__toggle"
            aria-expanded={open}
            aria-controls={panelId}
            aria-label={`Reasons for ${label}`}
            onClick={() => setOpen((v) => !v)}
          >
            <Glyph shape={open ? "chevron-up" : "chevron-down"} />
          </button>
        ) : null}
      </div>
      {open ? (
        <div id={panelId} className="factor__reasons">
          <p className="factor__meta">
            Score {formatScore(score)}, weight {formatScore(missing ? 0 : weight)}
          </p>
          <ul>
            {reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </li>
  );
}
