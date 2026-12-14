// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useEffect } from "react";
import { useLocation } from "react-router";
import { Disclaimer } from "../components/Disclaimer";
import { SIGNALS_GUIDE, SIGNALS_GUIDE_TITLE } from "../lib/signals";
import { Page } from "./page";
import "../styles/trades.css";

/**
 * In-app copy of docs/SIGNALS.md (ADR-142, DESIGN C-67). One section per widget; the ids match
 * the `guide_anchor` of the signals API so each widget links to its own section.
 */
export function SignalsGuide() {
  const hash = useLocation().hash;
  useEffect(() => {
    if (hash !== "") document.getElementById(hash.slice(1))?.scrollIntoView?.();
  }, [hash]);
  return (
    <Page title={SIGNALS_GUIDE_TITLE}>
      <article className="guide">
        <p>
          The Signals tab of a ticker page shows eight small widgets. They are
          display only: they use stored daily bars and this system&apos;s own
          runs, never change a score, rank or pick, and use no model text, no X
          or Twitter data and no new data provider.
        </p>
        <p>
          Every widget is a read of the past. Nothing here is investment advice
          or a forecast.
        </p>
        {SIGNALS_GUIDE.map((section) => (
          <section key={section.id} aria-labelledby={section.id}>
            <h2 id={section.id}>{section.title}</h2>
            <ul>
              {section.items.map((item) => (
                <li key={item.label}>
                  <strong>{item.label}:</strong> {item.text}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </article>
      <Disclaimer />
    </Page>
  );
}
