// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import { Glyph } from "../components/Glyph";
import { errorView } from "../lib/api/client";
import { useStatus } from "../lib/api/hooks";
import type { StatusResponse } from "../lib/api/types";

type Health = "ok" | "degraded" | "unconfigured" | "unreachable";

const HEALTH_WORD: Readonly<Record<Health, string>> = {
  ok: "Healthy",
  degraded: "Degraded",
  unconfigured: "Not configured",
  unreachable: "Unreachable",
};

function utcStamp(iso: string | null | undefined): string | null {
  if (iso === null || iso === undefined) return null;
  const at = new Date(iso);
  return Number.isNaN(at.getTime()) ? null : `${at.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

function HealthRow({ label, status, lastCall, extra }: { label: string; status: Health; lastCall: string | null | undefined; extra?: string | undefined }) {
  const stamp = utcStamp(lastCall);
  return (
    <li>
      <strong>{label}</strong> <Glyph shape={status === "ok" ? "circle" : "triangle"} /> <span>{HEALTH_WORD[status]}</span>
      {extra === undefined ? null : <span>{`, ${extra}`}</span>}
      <span>{stamp === null ? ". Unknown. No call has been recorded yet." : `, last call ${stamp}`}</span>
    </li>
  );
}

function Freshness({ status }: { status: StatusResponse }) {
  const latest = status.data_freshness.latest_bar_date;
  const session = status.last_completed_session;
  const behind = latest !== null && latest < session;
  return (
    <li className={behind ? "providers__stale" : undefined}>
      <strong>Data freshness</strong> <Glyph shape={behind ? "triangle" : "circle"} />{" "}
      <span>
        {latest === null
          ? "No bars stored yet."
          : behind
            ? `Latest bar ${latest}. The latest completed session is ${session}. Data is behind the latest session.`
            : `Latest bar ${latest} (latest completed session ${session})`}
      </span>
    </li>
  );
}

/** Models that wrote narrative text, newest first (FR-1528, TS-UI-945). Explanation text only. */
function ModelsUsed({ llm }: { llm: StatusResponse["llm"] }) {
  const used = llm.models_used ?? [];
  return (
    <div className="providers__models">
      <h3 className="providers__subheading">Language models used</h3>
      {used.length === 0 ? (
        <p>No language model has written any text. Every narrative so far comes from templates.</p>
      ) : (
        <ul>
          {used.map((m) => (
            <li key={m.model}>
              <span className="mono">{m.model}</span>
              {`: ${m.narratives} ${m.narratives === 1 ? "narrative" : "narratives"}, latest ${m.last_trade_date}`}
            </li>
          ))}
        </ul>
      )}
      <p>Language models only write the explanation text. They never change scores, picks, or orders.</p>
    </div>
  );
}

/** Provider, language model and data freshness health from GET /api/v1/status (DESIGN 9.6). */
export function ProvidersSection() {
  const query = useStatus();
  const status = query.data;
  let body;
  if (status === undefined && query.isError) {
    const { detail } = errorView(query.error);
    body = (
      <>
        <p>Status unavailable. The status service did not answer.</p>
        {detail === null ? null : <p className="mono">{detail}</p>}
        <Button label="Retry" onClick={() => void query.refetch()} loading={query.isFetching} loadingLabel="Retrying" />
      </>
    );
  } else if (status === undefined) {
    body = null;
  } else {
    const { llm } = status;
    const used = llm.template_fallback_last_run;
    body = (
      <ul className="providers__list">
        <HealthRow label="Market data" status={status.providers.market.status} lastCall={status.providers.market.last_success_at} />
        <HealthRow label="Fundamentals" status={status.providers.fundamentals.status} lastCall={status.providers.fundamentals.last_success_at} />
        <HealthRow
          label="Language model"
          status={llm.status}
          lastCall={llm.last_success_at}
          extra={[llm.model, used === null || used === undefined ? null : `${Math.round(used * 100)} percent of narratives used template text in the latest run`]
            .filter((p): p is string => p !== null)
            .join(", ") || undefined}
        />
        <Freshness status={status} />
      </ul>
    );
    body = (
      <>
        {body}
        <ModelsUsed llm={llm} />
      </>
    );
  }
  return (
    <Card heading="Providers and language model" loading={query.isPending} skeletonHeight="6rem">
      {body}
    </Card>
  );
}
