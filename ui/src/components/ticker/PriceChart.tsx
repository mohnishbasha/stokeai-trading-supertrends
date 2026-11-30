// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { UseQueryResult } from "@tanstack/react-query";
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { errorView, isNotFound } from "../../lib/api/client";
import type { BarsResponse } from "../../lib/api/types";
import { createPriceChart, readPalette, type PriceChart as Engine } from "../../lib/chart/engine";
import { buildChartModel, chartAriaLabel, cursorText, overlayHint, supertrendStats, type ChartModel } from "../../lib/chart/model";
import { OVERLAYS, visibleOverlays, type OverlayId } from "../../lib/chart/overlays";
import type { OrderFlowLevel } from "../../lib/quality";
import { useUiStore } from "../../store/ui";
import { Button } from "../Button";
import { DataQualityTag } from "../DataQualityTag";
import { EmptyState } from "../EmptyState";
import { ErrorState } from "../ErrorState";
import { Skeleton } from "../Skeleton";
import { ChartDataTable } from "./ChartDataTable";

export type Timeframe = "1d" | "1w";

type Props = {
  symbol: string;
  query: UseQueryResult<BarsResponse>;
  tf: Timeframe;
  onTimeframe: (tf: Timeframe) => void;
  invalidation: number | null;
};

const FLOW_LEVELS: ReadonlySet<string> = new Set(["intraday", "daily_estimate", "trades"]);

function flowLevel(resp: BarsResponse | undefined): OrderFlowLevel | null {
  const q = resp?.overlays["volume_flow"]?.at(-1)?.["quality"];
  return typeof q === "string" && FLOW_LEVELS.has(q) ? (q as OrderFlowLevel) : null;
}

/** Sessions moved by Earlier and Later. */
const PAN_STEP = 10;

/** The canvas: mounted once per table-or-chart swap, re-rendered in place when data or toggles change. */
function ChartCanvas({ model, visible, toolbar }: { model: ChartModel; visible: ReadonlySet<OverlayId>; toolbar: () => void }) {
  const host = useRef<HTMLDivElement>(null);
  const engine = useRef<Engine | null>(null);
  const [cursor, setCursor] = useState<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const el = host.current;
    if (el === null) return undefined;
    const chart = createPriceChart(el, readPalette(el));
    engine.current = chart;
    chart.onHover(setHover);
    const observer = new MutationObserver(() => chart.setPalette(readPalette(el)));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      observer.disconnect();
      chart.dispose();
      engine.current = null;
    };
  }, []);

  useEffect(() => {
    engine.current?.render(model, visible);
  }, [model, visible]);

  const move = (next: number | null) => {
    setCursor(next);
    engine.current?.setCursor(next);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const last = model.candles.length - 1;
    if (last < 0) return;
    const step = event.shiftKey ? 5 : 1;
    let next: number | null;
    switch (event.key) {
      case "ArrowLeft":
        next = cursor === null ? last : Math.max(0, cursor - step);
        break;
      case "ArrowRight":
        next = cursor === null ? last : Math.min(last, cursor + step);
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = last;
        break;
      case "Escape":
        move(null);
        toolbar();
        event.preventDefault();
        return;
      default:
        return;
    }
    event.preventDefault();
    move(next);
  };

  const shown = cursor ?? hover;
  return (
    <>
      <div className="chart__zoom" role="group" aria-label="Zoom and pan">
        <Button variant="quiet" label="Zoom in" onClick={() => engine.current?.zoom(1)} />
        <Button variant="quiet" label="Zoom out" onClick={() => engine.current?.zoom(-1)} />
        <Button variant="quiet" label="Earlier" onClick={() => engine.current?.pan(-PAN_STEP)} />
        <Button variant="quiet" label="Later" onClick={() => engine.current?.pan(PAN_STEP)} />
      </div>
      <div
        className="chart__app"
        role="application"
        aria-label={chartAriaLabel(model)}
        tabIndex={0}
        onKeyDown={onKeyDown}
        onBlur={() => move(null)}
      >
        <div ref={host} className="chart__canvas" aria-hidden="true" />
      </div>
      <p className="chart__live mono" data-testid="chart-live" aria-live="polite">
        {shown === null ? "" : cursorText(model, shown, visible)}
      </p>
    </>
  );
}

function OverlayToggles({ model, visible }: { model: ChartModel | null; visible: ReadonlySet<OverlayId> }) {
  const setOverlay = useUiStore((s) => s.setOverlay);
  const base = useId();
  return (
    <div className="overlay-toggles" role="toolbar" aria-label="Chart overlays">
      {OVERLAYS.map((o) => {
        const hint = model === null ? null : overlayHint(model, o.id);
        const pressed = visible.has(o.id) && hint === null;
        const hintId = `${base}-${o.id}`;
        return (
          <span key={o.id} className="overlay-toggle-wrap">
            <button
              type="button"
              className={`overlay-toggle overlay-toggle--${o.id}`}
              aria-pressed={pressed}
              aria-disabled={hint === null ? undefined : "true"}
              aria-describedby={hint === null ? undefined : hintId}
              onClick={() => {
                if (hint === null) setOverlay(o.id, !visible.has(o.id));
              }}
            >
              <span className={`overlay-toggle__swatch${o.dashed === true ? " overlay-toggle__swatch--dashed" : ""}`} data-token={o.token} aria-hidden="true" />
              {o.name}
            </button>
            {hint === null ? null : (
              <span id={hintId} role="tooltip" className="overlay-toggle__hint">
                {hint}
              </span>
            )}
          </span>
        );
      })}
    </div>
  );
}

/** DESIGN 9.2 chart region: toolbar, overlay toggles, the canvas or its table, and the footer. */
export function PriceChart({ symbol, query, tf, onTimeframe, invalidation }: Props) {
  const stored = useUiStore((s) => s.overlays);
  const visible = useMemo(() => visibleOverlays(stored), [stored]);
  const [asTable, setAsTable] = useState(false);
  const toolbarRef = useRef<HTMLDivElement>(null);
  const tfName = useId();
  const resp = query.data;
  const model = useMemo(() => (resp === undefined ? null : buildChartModel(resp, { invalidation })), [resp, invalidation]);
  const hasBars = model !== null && model.candles.length > 0;
  const stats = model === null ? null : supertrendStats(model);
  const flow = flowLevel(resp);

  let body;
  if (query.isPending) {
    body = <Skeleton shape="block" height="28rem" label={`Loading price bars for ${symbol}`} />;
  } else if (query.isError && !isNotFound(query.error)) {
    body = (
      <ErrorState
        title={`Could not load price bars for ${symbol}`}
        {...errorView(query.error)}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else if (!hasBars || model === null) {
    body = <EmptyState title="No price history for this ticker." />;
  } else if (asTable) {
    body = <ChartDataTable model={model} visible={visible} />;
  } else {
    body = <ChartCanvas model={model} visible={visible} toolbar={() => toolbarRef.current?.focus()} />;
  }

  return (
    <section
      aria-label="Chart"
      className="card chart"
      aria-busy={query.isPending ? "true" : undefined}
      data-supertrend-length={stats === null ? undefined : stats.length}
      data-supertrend-last={stats?.last ?? undefined}
      data-invalidation={invalidation ?? undefined}
    >
      <div className="chart__toolbar" role="toolbar" aria-label="Chart controls" tabIndex={-1} ref={toolbarRef}>
        <fieldset className="chart__tf">
          <legend>Timeframe</legend>
          {(["1d", "1w"] as const).map((value) => (
            <label key={value} className="chart__tf-option">
              <input type="radio" name={tfName} value={value} checked={tf === value} onChange={() => onTimeframe(value)} />
              {value}
            </label>
          ))}
        </fieldset>
        <Button
          variant="secondary"
          label={asTable ? "View as chart" : "View as table"}
          disabled={!hasBars}
          onClick={() => setAsTable((v) => !v)}
        />
        <Button variant="quiet" label="Reset overlays" onClick={() => useUiStore.setState({ overlays: {} })} />
      </div>
      <OverlayToggles model={hasBars ? model : null} visible={visible} />
      <div className="chart__body">{body}</div>
      <div className="chart__foot">
        {visible.has("volume") && hasBars ? (
          <p className="chart__volume-note">
            Volume panel: estimated buy and sell split.
            {flow === null ? null : <DataQualityTag kind="order_flow" level={flow} />}
          </p>
        ) : null}
        {model?.to !== null && model?.to !== undefined ? <p className="chart__asof mono">End-of-day data, as of {model.to}</p> : null}
        <p className="chart__attribution">
          <a href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
            Charting by TradingView
          </a>
        </p>
      </div>
    </section>
  );
}
