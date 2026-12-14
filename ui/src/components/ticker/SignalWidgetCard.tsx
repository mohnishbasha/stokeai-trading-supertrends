// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, useState } from "react";
import { Link } from "react-router";
import type { SignalWidget } from "../../lib/api/types";
import {
  scaleSeries,
  SIGNALS_GUIDE_PATH,
  STATUS_LABEL,
} from "../../lib/signals";
import { Glyph, type Shape } from "../Glyph";

const STATUS_SHAPE: Record<string, Shape> = {
  ok: "check",
  watch: "warn",
  alert: "warn",
  info: "info",
  unavailable: "bar",
};
const WIDTH = 240;
const HEIGHT = 56;

function Chart({ widget }: { widget: SignalWidget }) {
  const lines = scaleSeries(widget.series, WIDTH, HEIGHT);
  if (lines.length === 0) return null;
  return (
    <svg
      role="img"
      aria-label={`${widget.title} chart: ${widget.series.map((s) => s.label).join("; ")}`}
      className="sig-chart"
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      preserveAspectRatio="none"
    >
      {lines.map((points, i) => (
        <polyline
          key={widget.series[i]?.id ?? i}
          points={points}
          className={`sig-chart__line sig-chart__line--${i % 6}`}
          fill="none"
        />
      ))}
    </svg>
  );
}

function format(value: string | number | null, unit: string): string {
  if (value === null) return "n/a";
  return unit === "" || unit === "price" ? String(value) : `${value} ${unit}`;
}

/** DESIGN C-66: a widget card with a headline and status chip that expands to the detail. */
export function SignalWidgetCard({ widget }: { widget: SignalWidget }) {
  const [open, setOpen] = useState(false);
  const panel = useId();
  return (
    <section
      className={`card sig-card sig-card--${widget.status}`}
      aria-label={widget.title}
    >
      <h3 className="sig-card__title">{widget.title}</h3>
      {widget.hypothetical ? (
        <p className="sig-card__hypo">HYPOTHETICAL, not a forecast</p>
      ) : null}
      <p className="sig-card__head">
        <span className={`sig-chip sig-chip--${widget.status}`}>
          <Glyph shape={STATUS_SHAPE[widget.status] ?? "info"} />
          <span>{STATUS_LABEL[widget.status] ?? widget.status}</span>
        </span>{" "}
        <span>{widget.headline}</span>
      </p>
      <button
        type="button"
        className="btn btn--quiet sig-card__toggle"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen(!open)}
      >
        <span>{open ? "Hide details" : "Show details"}</span>
        <span className="sr-only"> for {widget.title}</span>
      </button>
      <div id={panel} hidden={!open} className="sig-card__detail">
        {open ? (
          <>
            <Chart widget={widget} />
            {widget.metrics.length === 0 ? null : (
              <dl className="sig-metrics">
                {widget.metrics.map((m) => (
                  <div key={m.key} className="sig-metrics__row">
                    <dt>{m.label}</dt>
                    <dd className="mono">{format(m.value, m.unit)}</dd>
                  </div>
                ))}
              </dl>
            )}
            {widget.notes.length === 0 ? null : (
              <ul className="sig-notes">
                {widget.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
            <p className="sig-card__how">
              <Link to={`${SIGNALS_GUIDE_PATH}#${widget.guide_anchor}`}>
                How this is computed
                <span className="sr-only">: {widget.title}</span>
              </Link>
            </p>
          </>
        ) : null}
      </div>
    </section>
  );
}
