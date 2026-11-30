// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ReactNode } from "react";
import { Link, useInRouterContext } from "react-router";
import type { Staleness } from "../lib/staleness";
import { Glyph } from "./Glyph";

type Props = { staleness: Staleness };

/** DESIGN C-15, copy 10.4. Polite status strip above the page content. */
/** The Runs link works inside the router and as a plain link outside it. */
function RunsLink() {
  return useInRouterContext() ? <Link to="/runs">Runs</Link> : <a href="/runs">Runs</a>;
}

export function StaleBanner({ staleness }: Props) {
  if (staleness.kind === "fresh" || staleness.kind === "pending") return null;
  let lead: string;
  let detail: ReactNode;
  switch (staleness.kind) {
    case "behind":
      lead = "These results are not from the latest session.";
      detail = (
        <>
          Showing {staleness.showing}. The latest completed session is {staleness.latest}. A run may be late or may have
          failed. See <RunsLink />.
        </>
      );
      break;
    case "run_failed":
      lead = "The latest run failed.";
      detail =
        staleness.showing === null
          ? "Nothing from the failed run was published."
          : `Showing the last good result from ${staleness.showing}. Nothing from the failed run was published.`;
      break;
    case "run_in_progress":
      lead = "A run is in progress.";
      detail = `${staleness.showing === null ? "Showing the last published result" : `Showing ${staleness.showing}`} until the new run is published. Current step: ${staleness.step}.`;
      break;
    case "unknown":
      lead = "Data freshness unknown.";
      detail = "The status service did not answer.";
      break;
  }
  return (
    <div className="stale-banner" role="status">
      <Glyph shape="warn" />
      <p>
        <strong>{lead}</strong>
        <span>{detail}</span>
      </p>
    </div>
  );
}
