// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** One outbound research link on the Ticker screen (PRD FR-733, DESIGN 9.2). */
export type ResearchLink = { id: "yahoo" | "morningstar"; label: string; href: string };

/**
 * Third-party research pages for a symbol. Plain outbound links only: nothing is embedded or
 * fetched. Morningstar uses its search page because its quote URLs need the exchange and a
 * stock or ETF path, and the API carries neither.
 */
export function researchLinks(symbol: string): ResearchLink[] {
  const s = encodeURIComponent(symbol.trim().toUpperCase());
  return [
    { id: "yahoo", label: "Yahoo Finance", href: `https://finance.yahoo.com/quote/${s}` },
    { id: "morningstar", label: "Morningstar", href: `https://www.morningstar.com/search?query=${s}` },
  ];
}
