// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { BandBadge } from "../components/Badge";
import { Button } from "../components/Button";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Glyph } from "../components/Glyph";
import { Skeleton } from "../components/Skeleton";
import { TrendRibbon } from "../components/TrendRibbon";
import { errorView } from "../lib/api/client";
import {
  useAddWatchlistItem,
  useDeleteWatchlistItem,
  useRankings,
  useSetItemGroups,
  useWatchlist,
  type RankingsParams,
} from "../lib/api/hooks";
import type { GroupResponse, RankingItem, RankingsResponse, WatchlistResponse } from "../lib/api/types";
import { isIsoDate } from "../lib/dates";
import { formatInteger, formatScore, pluralize } from "../lib/format";
import { nextSort, sortRankings, type Sort, type SortKey } from "../lib/sort";
import { Page } from "./page";
import "../styles/watchlist.css";

const PAGE_SIZE = 50;
const MAX_LIMIT = 200;

/** Reasons arrive as slugs such as "insufficient_history". */
function humanize(slug: string): string {
  return slug.replace(/[_-]+/g, " ").trim();
}

function problemText(error: unknown, fallback: string): string {
  return errorView(error).detail ?? fallback;
}

export function Watchlist() {
  const query = useWatchlist();
  const data = query.data;
  let body;
  if (query.isPending) {
    body = <Skeleton shape="table-row" label="Loading the watchlist" />;
  } else if (query.isError) {
    body = <ErrorState title="Could not load the watchlist" {...errorView(query.error)} onRetry={() => void query.refetch()} retrying={query.isFetching} />;
  } else if (data === undefined) {
    body = null;
  } else {
    body = <WatchlistView watchlist={data} />;
  }
  return (
    <Page title="Watchlist">
      {body}
      <Disclaimer variant="short" />
    </Page>
  );
}

function WatchlistView({ watchlist }: { watchlist: WatchlistResponse }) {
  const [group, setGroup] = useState("");
  const [dateInput, setDateInput] = useState<string | null>(null);
  const [limit, setLimit] = useState(PAGE_SIZE);
  const params: RankingsParams = { limit };
  if (group !== "") params.group = group;
  if (dateInput !== null && isIsoDate(dateInput)) params.date = dateInput;
  const rankings = useRankings(params);
  const date = dateInput ?? rankings.data?.date ?? "";

  return (
    <>
      <div className="wl__toolbar">
        <label className="wl__field">
          <span>Group</span>
          <select
            value={group}
            onChange={(event) => {
              setGroup(event.target.value);
              setLimit(PAGE_SIZE);
            }}
          >
            <option value="">All</option>
            {watchlist.groups.map((g) => (
              <option key={g.slug} value={g.slug}>
                {g.name}
              </option>
            ))}
          </select>
        </label>
        <label className="wl__field">
          <span>Date</span>
          <input type="date" value={date} onChange={(event) => setDateInput(event.target.value)} />
        </label>
        <p className="mono wl__count">
          {formatInteger(watchlist.count)} of {formatInteger(watchlist.max)} tickers
        </p>
      </div>
      <AddForm groups={watchlist.groups} />
      {watchlist.items.length === 0 ? (
        <EmptyState title="Your watchlist is empty" body="Add a ticker to start scoring it in the daily run." />
      ) : (
        <>
          <Ranking
            query={rankings}
            canLoadMore={limit < MAX_LIMIT}
            onLoadMore={() => setLimit((n) => Math.min(MAX_LIMIT, n + PAGE_SIZE))}
          />
          <Excluded rankings={rankings.data} />
          <ManageList watchlist={watchlist} />
        </>
      )}
    </>
  );
}

function AddForm({ groups }: { groups: GroupResponse[] }) {
  const [symbol, setSymbol] = useState("");
  const [groupSlug, setGroupSlug] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const messageId = useId();
  const add = useAddWatchlistItem();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const clean = symbol.trim().toUpperCase();
    if (clean === "") {
      setMessage("Enter a ticker symbol.");
      return;
    }
    setMessage(null);
    add.mutate(
      { symbol: clean, groups: groupSlug === "" ? [] : [groupSlug] },
      {
        onSuccess: () => setSymbol(""),
        onError: (error) => setMessage(problemText(error, "Could not add the ticker.")),
      },
    );
  };

  return (
    <form className="wl__add" onSubmit={submit} noValidate>
      <label className="wl__field">
        <span>Ticker symbol</span>
        <input
          type="text"
          value={symbol}
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          aria-invalid={message === null ? undefined : true}
          aria-describedby={message === null ? undefined : messageId}
          onChange={(event) => {
            setSymbol(event.target.value);
            setMessage(null);
          }}
        />
      </label>
      <label className="wl__field">
        <span>Add to group</span>
        <select value={groupSlug} onChange={(event) => setGroupSlug(event.target.value)}>
          <option value="">No group</option>
          {groups.map((g) => (
            <option key={g.slug} value={g.slug}>
              {g.name}
            </option>
          ))}
        </select>
      </label>
      <Button label="Add" type="submit" variant="primary" loading={add.isPending} loadingLabel="Adding" />
      <p className="wl__hint">Adding needs the API token (Settings).</p>
      {message === null ? null : (
        <p id={messageId} role="alert" className="wl__error">
          {message}
        </p>
      )}
    </form>
  );
}

const COLUMNS: Array<{ key: SortKey; label: string; srLabel?: string }> = [
  { key: "rank", label: "#", srLabel: "rank" },
  { key: "ticker", label: "Ticker" },
  { key: "score", label: "Score" },
  { key: "band", label: "Band" },
  { key: "confidence", label: "Conf" },
  { key: "direction", label: "Supertrend" },
  { key: "regime", label: "Regime" },
];

function Ranking({
  query,
  canLoadMore,
  onLoadMore,
}: {
  query: ReturnType<typeof useRankings>;
  canLoadMore: boolean;
  onLoadMore: () => void;
}) {
  const [sort, setSort] = useState<Sort>({ key: "rank", dir: "asc" });
  const data = query.data;
  if (query.isPending) return <Skeleton shape="table-row" label="Loading the ranking" />;
  if (query.isError) {
    return (
      <ErrorState
        title="Could not load the ranking"
        {...errorView(query.error)}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    );
  }
  if (data === undefined) return null;
  if (data.items.length === 0) {
    return <EmptyState title="No ranked tickers" body={`No ranked tickers for ${data.date}.`} />;
  }
  const rows = sortRankings(data.items, sort);
  const shown = data.offset + data.items.length;
  return (
    <section aria-label="Ranking" className="wl__ranking">
      <div className="wl__scroll">
        <table className="table wl__table" aria-label={`Ranking for ${data.date}`}>
          <thead>
            <tr>
              {COLUMNS.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  aria-sort={sort.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}
                >
                  <button type="button" className="wl__sort" onClick={() => setSort((s) => nextSort(s, c.key))}>
                    {c.label}
                    {c.srLabel === undefined ? null : <span className="sr-only"> {c.srLabel}</span>}
                    <span aria-hidden="true" className="wl__sort-mark">
                      {sort.key === c.key ? (sort.dir === "asc" ? "▲" : "▼") : ""}
                    </span>
                  </button>
                </th>
              ))}
              <th scope="col">Ribbon</th>
              <th scope="col">Data</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <RankingRow key={row.ticker} row={row} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="wl__rows mono">
        Rows {formatInteger(data.offset + 1)} to {formatInteger(shown)} of {formatInteger(data.total)}
      </p>
      {shown < data.total && canLoadMore ? <Button label="Load more" onClick={onLoadMore} loading={query.isFetching} /> : null}
    </section>
  );
}

function RankingRow({ row }: { row: RankingItem }) {
  const up = row.st_dir_d === 1;
  const down = row.st_dir_d === -1;
  const age = row.bars_since_flip;
  const direction = up ? "Up" : down ? "Down" : "No direction";
  return (
    <tr>
      <td className="mono">{formatInteger(row.rank)}</td>
      <td>
        <Link to={`/ticker/${row.ticker}`} className="mono wl__ticker">
          {row.ticker}
        </Link>
        {row.picked === null ? null : <span className="wl__pick"> {humanize(row.picked)}</span>}
      </td>
      <td className="mono">{formatScore(row.display_score)}</td>
      <td>
        <BandBadge band={row.band} />
      </td>
      <td className="mono">{formatInteger(row.confidence)}</td>
      <td>
        {up || down ? <Glyph shape={up ? "up" : "down"} /> : null}{" "}
        <span>{age === null ? direction : `${direction}, ${pluralize(age, "bar")}`}</span>
      </td>
      <td>{humanize(row.regime)}</td>
      <td className="wl__ribbon">
        <TrendRibbon ribbon={row.ribbon} barsSinceFlip={row.bars_since_flip} />
      </td>
      <td>
        {row.flags.length === 0 ? (
          <span>
            <Glyph shape="circle" /> ok
          </span>
        ) : (
          <span>
            <Glyph shape="triangle" /> {row.flags.map(humanize).join(", ")}
          </span>
        )}
      </td>
    </tr>
  );
}

function Excluded({ rankings }: { rankings: RankingsResponse | undefined }) {
  const remove = useRemove();
  const headingId = useId();
  const excluded = rankings?.excluded ?? [];
  if (excluded.length === 0) return null;
  return (
    <section aria-labelledby={headingId} className="wl__excluded">
      <h2 id={headingId} className="wl__h2">
        Excluded ({formatInteger(excluded.length)})
      </h2>
      <ul>
        {excluded.map((e) => (
          <li key={e.ticker}>
            <Link to={`/ticker/${e.ticker}`} className="mono">
              {e.ticker}
            </Link>
            : <span>{humanize(e.reason)}</span> <RemoveButton symbol={e.ticker} onRemove={remove.mutate} />
          </li>
        ))}
      </ul>
      {remove.error === null ? null : <p role="alert" className="wl__error">{problemText(remove.error, "Could not remove the ticker.")}</p>}
    </section>
  );
}

function RemoveButton({ symbol, onRemove }: { symbol: string; onRemove: (symbol: string) => void }) {
  return (
    <button type="button" className="btn btn--quiet" aria-label={`Remove ${symbol}`} onClick={() => onRemove(symbol)}>
      Remove
    </button>
  );
}

/** Remove a ticker and refresh both the watchlist and the ranking. */
function useRemove() {
  const qc = useQueryClient();
  const del = useDeleteWatchlistItem();
  return {
    error: del.error,
    pending: del.isPending,
    mutate: (symbol: string) =>
      del.mutate(symbol, { onSuccess: () => void qc.invalidateQueries({ queryKey: ["rankings"] }) }),
  };
}

function ManageList({ watchlist }: { watchlist: WatchlistResponse }) {
  const remove = useRemove();
  const setGroups = useSetItemGroups();
  const headingId = useId();
  const failure = remove.error ?? setGroups.error;
  return (
    <section aria-labelledby={headingId} className="wl__manage">
      <h2 id={headingId} className="wl__h2">
        Manage tickers
      </h2>
      {failure === null ? null : <p role="alert" className="wl__error">{problemText(failure, "Could not save the change.")}</p>}
      <ul aria-label="Manage tickers" className="wl__list">
        {watchlist.items.map((item) => (
          <li key={item.symbol}>
            <Link to={`/ticker/${item.symbol}`} className="mono">
              {item.symbol}
            </Link>{" "}
            <span className="wl__name">{item.name}</span>
            <span className="wl__groups">
              {watchlist.groups.map((g) => {
                const checked = item.groups.includes(g.slug);
                return (
                  <label key={g.slug}>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() =>
                        setGroups.mutate({
                          symbol: item.symbol,
                          groups: checked ? item.groups.filter((s) => s !== g.slug) : [...item.groups, g.slug],
                        })
                      }
                    />{" "}
                    {g.name}
                  </label>
                );
              })}
            </span>
            <RemoveButton symbol={item.symbol} onRemove={remove.mutate} />
          </li>
        ))}
      </ul>
    </section>
  );
}
