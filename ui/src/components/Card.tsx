// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, type ReactNode } from "react";
import { Glyph } from "./Glyph";
import { Skeleton } from "./Skeleton";

type Props = {
  as?: "section" | "article" | "li" | "div";
  heading?: string;
  headingLevel?: 2 | 3 | 4;
  children?: ReactNode;
  padding?: "default" | "none";
  loading?: boolean;
  skeletonHeight?: string | number;
  /** A one-line stale note shown at the top with an icon (DESIGN C-02, S state). */
  staleNote?: string;
};

export function Card({
  as: Tag = "section",
  heading,
  headingLevel = 2,
  children,
  padding = "default",
  loading = false,
  skeletonHeight = "8rem",
  staleNote,
}: Props) {
  const headingId = useId();
  const H = `h${headingLevel}` as const;
  const className = padding === "none" ? "card card--flush" : "card";
  return (
    <Tag
      className={className}
      aria-labelledby={heading === undefined ? undefined : headingId}
      aria-busy={loading ? "true" : undefined}
    >
      {staleNote !== undefined ? (
        <p className="card__stale">
          <Glyph shape="warn" />
          <span>{staleNote}</span>
        </p>
      ) : null}
      {heading !== undefined ? (
        <H id={headingId} className="card__heading">
          {heading}
        </H>
      ) : null}
      {loading ? <Skeleton shape="block" height={skeletonHeight} /> : children}
    </Tag>
  );
}
