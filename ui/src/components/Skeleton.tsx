// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useEffect, useState, type CSSProperties } from "react";

export type SkeletonShape = "line" | "block" | "pill" | "dial" | "ribbon" | "table-row";

/** Announce loading only after this delay so fast responses do not chatter (DESIGN C-12). */
export const LOADING_ANNOUNCE_MS = 400;

type Props = {
  shape: SkeletonShape;
  width?: string | number;
  height?: string | number;
  label?: string;
};

function size(value: string | number | undefined): string | undefined {
  return typeof value === "number" ? `${value}px` : value;
}

export function Skeleton({ shape, width, height, label = "Loading" }: Props) {
  const [announce, setAnnounce] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setAnnounce(true), LOADING_ANNOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, []);
  const style: CSSProperties = {};
  const w = size(width);
  const h = size(height);
  if (w !== undefined) style.width = w;
  if (h !== undefined) style.height = h;
  return (
    <div className={`skeleton skeleton--${shape}`} aria-busy="true" style={style}>
      {announce ? <span className="sr-only">{label}</span> : null}
    </div>
  );
}
