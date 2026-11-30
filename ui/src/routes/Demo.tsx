// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link } from "react-router";
import { Disclaimer } from "../components/Disclaimer";
import { ErrorState } from "../components/ErrorState";
import { Glyph, type Shape } from "../components/Glyph";
import { Skeleton } from "../components/Skeleton";
import { errorView } from "../lib/api/client";
import { useDemo, type DemoFunction } from "../lib/api/demo";
import { NotFound } from "./NotFound";
import { Page } from "./page";

type Status = DemoFunction["status"];

/** Each status has its own shape and word, so it never depends on color alone. */
const STATUS_SHAPE: Record<Status, Shape> = { PASS: "circle", FAIL: "warn", SKIP: "bar" };
const STATUSES: Status[] = ["PASS", "FAIL", "SKIP"];

const SCREEN_LABELS: Record<string, string> = {
  "/": "Today",
  "/watchlist": "Watchlist",
  "/track-record": "Track record",
  "/runs": "Runs",
  "/settings": "Settings",
  "/demo": "Demo tour",
};

/** "Ticker FXL" for /ticker/FXL, the nav label for the other screens. */
function screenLabel(path: string): string {
  const ticker = /^\/ticker\/([^/]+)$/.exec(path);
  if (ticker !== null) return `Ticker ${decodeURIComponent(ticker[1] ?? "")}`;
  return SCREEN_LABELS[path] ?? path;
}

function StatusMark({ status }: { status: Status }) {
  return (
    <span className={`demo-status demo-status--${status.toLowerCase()}`}>
      <Glyph shape={STATUS_SHAPE[status]} />
      <span>{status}</span>
    </span>
  );
}

function summary(functions: DemoFunction[]): string {
  const counts = STATUSES.map((s) => `${functions.filter((f) => f.status === s).length} ${s}`);
  return `${functions.length} functions: ${counts.join(", ")}.`;
}

/** DESIGN 9.7. Only in demo mode; otherwise the not-found screen. */
export function Demo() {
  const query = useDemo();
  if (query.isOff || query.data === null) return <NotFound />;
  let body;
  if (query.isPending) {
    body = <Skeleton shape="table-row" label="Checking the demo matrix" />;
  } else if (query.isError) {
    body = (
      <ErrorState
        title="Could not check the demo matrix"
        {...errorView(query.error)}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  } else {
    const { functions, checked_at: checkedAt } = query.data;
    body = (
      <>
        <p>
          {summary(functions)} <span className="mono">Checked at {checkedAt}.</span>
        </p>
        <table aria-label="Demo matrix" className="table">
          <thead>
            <tr>
              <th scope="col">Function</th>
              <th scope="col">Status</th>
              <th scope="col">Shown on</th>
              <th scope="col">Detail</th>
              <th scope="col">Sprint</th>
            </tr>
          </thead>
          <tbody>
            {functions.map((fn) => (
              <tr key={fn.function}>
                <td>{fn.function}</td>
                <td>
                  <StatusMark status={fn.status} />
                </td>
                <td>
                  <Link to={fn.screen}>{screenLabel(fn.screen)}</Link>
                </td>
                <td>{fn.detail}</td>
                <td className="mono">{fn.sprint}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </>
    );
  }
  return (
    <Page title="Demo tour">
      <p>
        Every product function in the demo matrix, the screen that shows it, and its live status. The checks are read-only;
        {" "}<code>make demo-verify</code> also drives every screen and saves a screenshot of each.
      </p>
      {body}
      <Disclaimer variant="short" />
    </Page>
  );
}
