// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useState, type KeyboardEvent, type MouseEvent } from "react";
import { cellDescription, describeRibbon } from "../lib/ribbon";
import { Skeleton } from "./Skeleton";

type Props = {
  /** One character per session, oldest first: "U" up, "D" down. */
  ribbon: string;
  barsSinceFlip?: number | null | undefined;
  /** Optional ISO dates aligned with the ribbon characters, used in the cell text. */
  dates?: readonly string[] | undefined;
  sessions?: number;
  loading?: boolean;
};

const CELL = 4;
const GAP = 0;

/**
 * DESIGN C-05 and 5.1. Up cells are full height, down cells half height and bottom aligned,
 * so direction never depends on color. Shorter histories are padded with empty cells on the left.
 */
export function TrendRibbon({ ribbon, barsSinceFlip, dates, sessions = 60, loading = false }: Props) {
  const [cursor, setCursor] = useState<number | null>(null);
  if (loading) return <Skeleton shape="ribbon" />;

  if (ribbon.length === 0) {
    return (
      <div className="ribbon ribbon--empty" role="img" aria-label="No trend history">
        <div className="ribbon__empty-strip" />
        <p className="ribbon__caption">No trend history</p>
      </div>
    );
  }

  const visible = ribbon.slice(-sessions);
  const visibleDates = dates?.slice(Math.max(0, dates.length - visible.length));
  const pad = sessions - visible.length;
  const width = sessions * CELL;
  const label = describeRibbon(visible, barsSinceFlip);

  const describe = (cell: number): string =>
    cell < pad ? "No session data" : cellDescription(visible, cell - pad, visibleDates);

  const cellAt = (event: MouseEvent<HTMLDivElement>): number => {
    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0) return sessions - 1;
    const ratio = (event.clientX - rect.left) / rect.width;
    return Math.min(sessions - 1, Math.max(0, Math.floor(ratio * sessions)));
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const last = sessions - 1;
    const current = cursor ?? last;
    let next: number | null;
    if (event.key === "ArrowLeft") next = Math.max(pad, current - 1);
    else if (event.key === "ArrowRight") next = Math.min(last, current + 1);
    else if (event.key === "Home") next = pad;
    else if (event.key === "End") next = last;
    else if (event.key === "Escape") next = null;
    else return;
    event.preventDefault();
    setCursor(next);
  };

  const cells = [];
  const flips = [];
  for (let i = 0; i < sessions; i += 1) {
    const c = i < pad ? null : visible[i - pad];
    const x = i * CELL;
    if (c === "U") {
      cells.push(<rect key={i} className="ribbon__cell ribbon__cell--up" x={x} y={2} width={CELL - GAP} height="6" />);
    } else if (c === "D") {
      cells.push(<rect key={i} className="ribbon__cell ribbon__cell--down" x={x} y={5} width={CELL - GAP} height="3" />);
    } else {
      cells.push(<rect key={i} className="ribbon__cell ribbon__cell--empty" x={x} y={2} width={CELL - GAP} height="6" />);
    }
    const prev = i - 1 < pad ? null : visible[i - 1 - pad];
    if ((c === "U" || c === "D") && (prev === "U" || prev === "D") && c !== prev) {
      flips.push(<line key={`f${i}`} className="ribbon__flip" x1={x - GAP / 2} x2={x - GAP / 2} y1={0} y2={10} />);
    }
  }

  return (
    <div className="ribbon">
      <div
        className="ribbon__track"
        role="img"
        aria-label={label}
        tabIndex={0}
        onKeyDown={onKeyDown}
        onFocus={() => setCursor(sessions - 1)}
        onBlur={() => setCursor(null)}
        onMouseMove={(event) => setCursor(cellAt(event))}
        onClick={(event) => setCursor(cellAt(event))}
        onMouseLeave={() => setCursor(null)}
      >
        <svg viewBox={`0 0 ${width} 10`} preserveAspectRatio="none" aria-hidden="true" focusable="false">
          {cells}
          {flips}
          <rect
            className="ribbon__today"
            x={(sessions - 1) * CELL - 0.5}
            y={1.5}
            width={CELL}
            height={7}
            fill="none"
          />
          {cursor !== null ? (
            <rect className="ribbon__cursor" x={cursor * CELL - 0.5} y={0.5} width={CELL} height={9} fill="none" />
          ) : null}
        </svg>
      </div>
      <p className="ribbon__live" data-testid="ribbon-live" aria-live="polite">
        {cursor === null ? "" : describe(cursor)}
      </p>
    </div>
  );
}
