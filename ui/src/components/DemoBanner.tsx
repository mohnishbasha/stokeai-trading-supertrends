// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

export const DEMO_BANNER_TEXT = "DEMO DATA: synthetic prices, not real markets";

/** DESIGN C-16. Sticky at the top of every route in demo mode; not dismissible. */
export function DemoBanner() {
  return (
    <section className="demo-banner" aria-label="Demo mode">
      <p className="demo-banner__text">{DEMO_BANNER_TEXT}</p>
    </section>
  );
}
