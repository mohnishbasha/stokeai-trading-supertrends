// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { errorView } from "../../lib/api/client";
import { useTickerSignals } from "../../lib/api/hooks";
import { SIGNALS_GUIDE_PATH, SIGNALS_NAV_LABEL } from "../../lib/signals";
import { Link } from "react-router";
import { Disclaimer } from "../Disclaimer";
import { ErrorState } from "../ErrorState";
import { Skeleton } from "../Skeleton";
import { SignalWidgetCard } from "./SignalWidgetCard";
import "../../styles/signals.css";

/** The Signals tab of the ticker page (ADR-142): display-only widgets from stored data. */
export function SignalsTab({ symbol }: { symbol: string }) {
  const query = useTickerSignals(symbol);
  let body;
  if (query.isPending) {
    body = (
      <Skeleton
        shape="block"
        height="8rem"
        label={`Loading signals for ${symbol}`}
      />
    );
  } else if (query.isError) {
    body = (
      <ErrorState
        title={`Could not load the signals for ${symbol}`}
        {...errorView(query.error)}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else {
    body = (
      <div className="sig-grid">
        {query.data.widgets.map((w) => (
          <SignalWidgetCard key={w.id} widget={w} />
        ))}
      </div>
    );
  }
  return (
    <>
      <p className="sig-intro">
        Display only. These widgets use stored daily bars and this system&apos;s
        own runs; they never change a score, rank or pick.{" "}
        <Link to={SIGNALS_GUIDE_PATH}>{SIGNALS_NAV_LABEL}</Link>
      </p>
      {body}
      <Disclaimer payloadDisclaimer={query.data?.disclaimer} />
    </>
  );
}
