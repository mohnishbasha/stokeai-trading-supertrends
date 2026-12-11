// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/**
 * Small decorative shapes that carry meaning together with a word (DESIGN 2.6, 11.3). Every
 * glyph is aria-hidden; the adjacent text is what assistive technology reads.
 */
export type Shape =
  | "up"
  | "down"
  | "bar"
  | "chevron-up"
  | "chevron-down"
  | "info"
  | "warn"
  | "circle"
  | "triangle"
  | "square"
  | "check"
  | "cross"
  | "external";

const PATHS: Record<Shape, string> = {
  up: "M6 2 L11 10 L1 10 Z",
  down: "M6 10 L11 2 L1 2 Z",
  bar: "M1 5 H11 V7 H1 Z",
  "chevron-up": "M2 8 L6 4 L10 8",
  "chevron-down": "M2 4 L6 8 L10 4",
  info: "M6 1 A5 5 0 1 1 5.99 1 Z M5.25 5 H6.75 V9.5 H5.25 Z M5.25 2.75 H6.75 V4.25 H5.25 Z",
  warn: "M6 1 L11.5 11 H0.5 Z M5.3 4.5 H6.7 V8 H5.3 Z M5.3 8.8 H6.7 V10 H5.3 Z",
  circle: "M6 2 A4 4 0 1 1 5.99 2 Z",
  triangle: "M6 2 L10.5 10 H1.5 Z",
  square: "M2.5 2.5 H9.5 V9.5 H2.5 Z",
  check: "M2 6.5 L5 9.5 L10 3",
  cross: "M2.5 2.5 L9.5 9.5 M9.5 2.5 L2.5 9.5",
  external: "M5 2.5 H2.5 V9.5 H9.5 V7 M7 2 H10 V5 M10 2 L5.5 6.5",
};

const STROKED: ReadonlySet<Shape> = new Set(["chevron-up", "chevron-down", "check", "cross", "external"]);

export function Glyph({ shape, size = 12, className }: { shape: Shape; size?: number; className?: string }) {
  const stroked = STROKED.has(shape);
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      data-shape={shape}
      className={className === undefined ? "glyph" : `glyph ${className}`}
      width={size}
      height={size}
      viewBox="0 0 12 12"
    >
      <path
        d={PATHS[shape]}
        fill={stroked ? "none" : "currentColor"}
        fillRule="evenodd"
        stroke={stroked ? "currentColor" : "none"}
        strokeWidth={stroked ? 1.75 : 0}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
