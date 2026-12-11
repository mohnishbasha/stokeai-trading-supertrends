// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ReactNode } from "react";
import { formatInteger } from "../lib/format";

export type ChipGroup = { slug: string; name: string; count: number };

type Props = {
  /** Accessible name of the chip set, for example "Filter by watchlist". */
  label: string;
  groups: readonly ChipGroup[];
  /** The "All" count: every ticker across all lists, each counted once. */
  total: number;
  selected: string | null;
  onChange: (slug: string | null) => void;
  /** Shown instead of the chips when no list has a ticker. */
  emptyHint?: ReactNode;
};

/**
 * DESIGN C-24. A single-select segmented chip set: "All (N)" plus one chip per watchlist with
 * its ticker count. Empty lists are hidden. Each chip is a toggle button with aria-pressed, so
 * the selection is announced without relying on color.
 */
export function GroupChips({ label, groups, total, selected, onChange, emptyHint }: Props) {
  const shown = groups.filter((g) => g.count > 0);
  if (shown.length === 0) return emptyHint === undefined ? null : <div className="group-chips">{emptyHint}</div>;
  const chip = (slug: string | null, name: string, count: number) => {
    const pressed = selected === slug;
    return (
      <button
        key={slug ?? "all"}
        type="button"
        className="group-chips__chip"
        aria-pressed={pressed}
        onClick={() => onChange(slug)}
      >
        <span>{name}</span> <span className="group-chips__count mono">({formatInteger(count)})</span>
      </button>
    );
  };
  return (
    <div role="group" aria-label={label} className="group-chips">
      {chip(null, "All", total)}
      {shown.map((g) => chip(g.slug, g.name, g.count))}
    </div>
  );
}
