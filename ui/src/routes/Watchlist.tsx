// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useQueryClient } from "@tanstack/react-query";
import { useId, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { BandBadge } from "../components/Badge";
import { Button } from "../components/Button";
import { Disclaimer } from "../components/Disclaimer";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { Glyph } from "../components/Glyph";
import { GroupChips } from "../components/GroupChips";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { DataQualityTag } from "../components/DataQualityTag";
import { Skeleton } from "../components/Skeleton";
import { StaleBanner } from "../components/StaleBanner";
import { TrendRibbon } from "../components/TrendRibbon";
import { errorView } from "../lib/api/client";
import {
  useAddWatchlistGroup,
  useAddWatchlistItem,
  useDeleteWatchlistGroup,
  useDeleteWatchlistItem,
  useRankings,
  useSeedWatchlist,
  useSetItemGroups,
  useStatus,
  useWatchlist,
  type RankingsParams,
} from "../lib/api/hooks";
import type { GroupResponse, RankingItem, RankingsResponse, WatchlistResponse } from "../lib/api/types";
import { isIsoDate } from "../lib/dates";
import { formatInteger, formatScore, pluralize } from "../lib/format";
import { deriveStaleness } from "../lib/staleness";
import { DEFAULT_SORT, nextSort, parseSort, sortRankings, type Sort, type SortKey } from "../lib/sort";
import { toast } from "../store/toast";
import type { BarsLevel } from "../lib/quality";
import { Page } from "./page";
import "../styles/watchlist.css";

const PAGE_SIZE = 50;
const MAX_LIMIT = 200;

/** Reasons arrive as slugs such as "insufficient_history". */
function humanize(slug: string): string {
  return slug.replace(/[_-]+/g, " ").trim();
}

/** DESIGN 9.3 write errors: the API detail as plain text, else the copy for 401 and 429. */
function problemText(error: unknown, fallback: string): string {
  const { detail, status } = errorView(error);
  if (detail !== null) return detail;
  if (status === 401) return "The token was not accepted. Open Settings to enter a valid token.";
  if (status === 429) return "Too many changes in a short time. Wait a moment and try again.";
  return fallback;
}

const BARS_LEVELS: ReadonlySet<string> = new Set(["ok", "degraded", "stale", "insufficient_history", "inconsistent"]);

function formatRelVol(value: number | null | undefined): string {
  return value === null || value === undefined ? "n/a" : `${value.toFixed(2)}x`;
}

/** Fold one key into the URL query, dropping it when it is empty or the default. */
function withParam(params: URLSearchParams, key: string, value: string | null): URLSearchParams {
  const next = new URLSearchParams(params);
  if (value === null || value === "") next.delete(key);
  else next.set(key, value);
  return next;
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

/** Case-insensitive match on the symbol or the company name. */
function matches(term: string, symbol: string, name: string | null | undefined): boolean {
  if (term === "") return true;
  const t = term.toLowerCase();
  return symbol.toLowerCase().includes(t) || (name ?? "").toLowerCase().includes(t);
}

function WatchlistView({ watchlist }: { watchlist: WatchlistResponse }) {
  // List, date and sort live in the URL so a view can be shared and reloaded (DESIGN 9.3).
  const [searchParams, setSearchParams] = useSearchParams();
  const group = searchParams.get("group") ?? "";
  const dateParam = searchParams.get("date");
  const dateInput = dateParam !== null && isIsoDate(dateParam) ? dateParam : null;
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [search, setSearch] = useState("");
  const [manageOpen, setManageOpen] = useState(false);
  const manageId = useId();
  // A date being typed stays in the field until it is a complete date; then it moves to the URL.
  const [draft, setDraft] = useState<string | null>(null);
  const term = search.trim();
  // A search filters the loaded rows, so it asks for the largest page the API serves.
  const params: RankingsParams = { limit: term === "" ? limit : MAX_LIMIT };
  if (group !== "") params.group = group;
  if (dateInput !== null) params.date = dateInput;
  const rankings = useRankings(params);
  const date = dateInput ?? rankings.data?.date ?? "";
  const status = useStatus();
  const staleness = deriveStaleness({ showing: rankings.data?.date ?? null, status: status.data, failed: status.isError });
  const selected = watchlist.groups.find((g) => g.slug === group);

  return (
    <>
      <StaleBanner staleness={staleness} />
      <GroupChips
        label="Filter by watchlist"
        groups={watchlist.groups.map((g) => ({ slug: g.slug, name: g.name, count: g.symbols.length }))}
        total={watchlist.count}
        selected={group === "" ? null : group}
        onChange={(slug) => {
          setSearchParams(withParam(searchParams, "group", slug), { replace: true });
          setLimit(PAGE_SIZE);
        }}
      />
      <div className="wl__toolbar">
        <label className="wl__field wl__field--search">
          <span>Search tickers</span>
          <input
            type="search"
            value={search}
            placeholder="Symbol or name"
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <label className="wl__field">
          <span>Date</span>
          <input
            type="date"
            value={draft ?? date}
            onChange={(event) => {
              const next = event.target.value;
              if (isIsoDate(next) || next === "") {
                setSearchParams(withParam(searchParams, "date", next), { replace: true });
                setDraft(next === "" ? "" : null);
              } else setDraft(next);
            }}
          />
        </label>
        <p className="mono wl__count">
          {selected === undefined
            ? `${formatInteger(watchlist.count)} of ${formatInteger(watchlist.max)} tickers in all lists`
            : `${formatInteger(selected.symbols.length)} tickers in ${selected.name}`}
        </p>
      </div>
      {watchlist.items.length === 0 ? (
        <SeedEmpty />
      ) : (
        <>
          <Ranking
            group={group}
            search={term}
            sort={parseSort(searchParams.get("sort"), searchParams.get("dir"))}
            onSort={(next) => {
              const params = withParam(searchParams, "sort", next.key === DEFAULT_SORT.key && next.dir === DEFAULT_SORT.dir ? null : next.key);
              setSearchParams(withParam(params, "dir", params.has("sort") ? next.dir : null), { replace: true });
            }}
            query={rankings}
            canLoadMore={term === "" && limit < MAX_LIMIT}
            onLoadMore={() => setLimit((n) => Math.min(MAX_LIMIT, n + PAGE_SIZE))}
          />
          <Excluded rankings={rankings.data} />
        </>
      )}
      <section aria-label="Manage lists" className="wl__manage-panel">
        <button
          type="button"
          className="wl__disclosure"
          aria-expanded={manageOpen}
          aria-controls={manageId}
          onClick={() => setManageOpen((v) => !v)}
        >
          <Glyph shape={manageOpen ? "chevron-up" : "chevron-down"} />
          <span>Manage lists</span>
        </button>
        {manageOpen ? (
          <div id={manageId} className="wl__manage-body">
            <p className="wl__hint">Add tickers, create or delete lists, and change which lists a ticker is in.</p>
            <AddForm groups={watchlist.groups} />
            <ManageGroups groups={watchlist.groups} />
            {watchlist.items.length === 0 ? null : <ManageList watchlist={watchlist} group={group} search={term} />}
          </div>
        ) : null}
      </section>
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
        onSuccess: () => {
          setSymbol("");
          toast(`Added ${clean} to the watchlist`);
        },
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
        <span>Add to list</span>
        <select value={groupSlug} onChange={(event) => setGroupSlug(event.target.value)}>
          <option value="">No list</option>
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

function SeedEmpty() {
  const seed = useSeedWatchlist();
  return (
    <>
      <EmptyState
        title="Your watchlist is empty"
        body="Add a ticker above, or seed the list from the default set."
        action={{
          label: "Seed default list",
          onClick: () => seed.mutate(undefined, { onSuccess: () => toast("Seeded the default watchlist") }),
        }}
      />
      <p className="wl__hint">Seeding needs the API token (Settings).</p>
      {seed.error === null ? null : (
        <p role="alert" className="wl__error">
          {problemText(seed.error, "Could not seed the default list.")}
        </p>
      )}
    </>
  );
}

const SLUG_PATTERN = /^[a-z0-9][a-z0-9-]*$/;

function ManageGroups({ groups }: { groups: GroupResponse[] }) {
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<GroupResponse | null>(null);
  const messageId = useId();
  const create = useAddWatchlistGroup();
  const del = useDeleteWatchlistGroup();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const cleanSlug = slug.trim().toLowerCase();
    const cleanName = name.trim();
    if (!SLUG_PATTERN.test(cleanSlug)) {
      setMessage("Enter a slug of lowercase letters, digits and hyphens.");
      return;
    }
    if (cleanName === "") {
      setMessage("Enter a list name.");
      return;
    }
    setMessage(null);
    create.mutate(
      { slug: cleanSlug, name: cleanName, position: groups.length + 1 },
      {
        onSuccess: () => {
          setSlug("");
          setName("");
          toast(`Created the list ${cleanName}`);
        },
        onError: (error) => setMessage(problemText(error, "Could not create the list.")),
      },
    );
  };

  return (
    <section aria-label="Manage watchlists" className="wl__groups-admin">
      <form className="wl__add" onSubmit={submit} noValidate>
        <label className="wl__field">
          <span>List slug</span>
          <input
            type="text"
            value={slug}
            autoComplete="off"
            spellCheck={false}
            aria-invalid={message === null ? undefined : true}
            aria-describedby={message === null ? undefined : messageId}
            onChange={(event) => {
              setSlug(event.target.value);
              setMessage(null);
            }}
          />
        </label>
        <label className="wl__field">
          <span>List name</span>
          <input type="text" value={name} autoComplete="off" onChange={(event) => setName(event.target.value)} />
        </label>
        <Button label="Create list" type="submit" variant="secondary" loading={create.isPending} loadingLabel="Creating" />
        {message === null ? null : (
          <p id={messageId} role="alert" className="wl__error">
            {message}
          </p>
        )}
      </form>
      {groups.length === 0 ? null : (
        <ul aria-label="Watchlists" className="wl__list">
          {groups.map((g) => (
            <li key={g.slug}>
              <span>{g.name}</span> <span className="wl__name mono">{g.slug}</span>{" "}
              <span className="wl__name">{pluralize(g.symbols.length, "ticker")}</span>
              <button type="button" className="btn btn--quiet" aria-label={`Delete list ${g.name}`} onClick={() => setDeleting(g)}>
                Delete list
              </button>
            </li>
          ))}
        </ul>
      )}
      {deleting === null ? null : (
        <ConfirmDialog
          title={`Delete the list ${deleting.name}?`}
          body="Tickers in the list stay on the watchlist; only the list is removed."
          confirmLabel="Delete list"
          destructive
          pending={del.isPending}
          error={del.error === null ? null : problemText(del.error, "Could not delete the list.")}
          onCancel={() => {
            del.reset();
            setDeleting(null);
          }}
          onConfirm={() =>
            del.mutate(deleting.slug, {
              onSuccess: () => {
                toast(`Deleted the list ${deleting.name}`);
                setDeleting(null);
              },
            })
          }
        />
      )}
    </section>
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
  { key: "relvol", label: "RelV" },
];

function Ranking({
  query,
  group,
  search,
  sort,
  onSort,
  canLoadMore,
  onLoadMore,
}: {
  group: string;
  search: string;
  sort: Sort;
  onSort: (sort: Sort) => void;
  query: ReturnType<typeof useRankings>;
  canLoadMore: boolean;
  onLoadMore: () => void;
}) {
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
    if (group !== "") return <EmptyState title="No ranked tickers in this list" body="Add a ticker to the list under Manage lists, or choose another list." />;
    return <EmptyState title="No ranked tickers" body={`No ranked tickers for ${data.date}.`} />;
  }
  const rows = sortRankings(
    data.items.filter((row) => matches(search, row.ticker, row.name)),
    sort,
  );
  const shown = data.offset + data.items.length;
  if (rows.length === 0) return <EmptyState title="No matching tickers" body={`No ranked ticker matches "${search}".`} />;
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
                  <button type="button" className="wl__sort" onClick={() => onSort(nextSort(sort, c.key))}>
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
        {search === ""
          ? `Rows ${formatInteger(data.offset + 1)} to ${formatInteger(shown)} of ${formatInteger(data.total)}`
          : `${formatInteger(rows.length)} ${rows.length === 1 ? "match" : "matches"} for "${search}"`}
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
        {row.name === null || row.name === undefined || row.name === "" ? null : <span className="wl__name"> {row.name}</span>}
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
      <td className="mono">{formatRelVol(row.relative_volume)}</td>
      <td className="wl__ribbon">
        <TrendRibbon ribbon={row.ribbon} barsSinceFlip={row.bars_since_flip} />
      </td>
      <td>
        {row.data_quality !== null && row.data_quality !== undefined && BARS_LEVELS.has(row.data_quality) ? (
          <DataQualityTag kind="bars" level={row.data_quality as BarsLevel} />
        ) : (
          <span>{row.data_quality === null || row.data_quality === undefined ? "n/a" : humanize(row.data_quality)}</span>
        )}
      </td>
    </tr>
  );
}

function Excluded({ rankings }: { rankings: RankingsResponse | undefined }) {
  const remove = useRemove();
  const [open, setOpen] = useState(false);
  const listId = useId();
  const excluded = rankings?.excluded ?? [];
  if (excluded.length === 0) return null;
  return (
    <section aria-label={`Not ranked today (${formatInteger(excluded.length)})`} className="wl__excluded">
      <button type="button" className="wl__disclosure" aria-expanded={open} aria-controls={listId} onClick={() => setOpen((v) => !v)}>
        <Glyph shape={open ? "chevron-up" : "chevron-down"} />
        <span>Not ranked today ({formatInteger(excluded.length)})</span>
      </button>
      {open ? (
        <ul id={listId}>
          {excluded.map((e) => (
            <li key={e.ticker}>
              <Link to={`/ticker/${e.ticker}`} className="mono">
                {e.ticker}
              </Link>
              : <span>{humanize(e.reason)}</span> <RemoveButton symbol={e.ticker} onRemove={remove.request} />
            </li>
          ))}
        </ul>
      ) : null}
      {remove.dialog}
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

/** Remove a ticker (after a ConfirmDialog) and refresh both the watchlist and the ranking. */
function useRemove() {
  const qc = useQueryClient();
  const del = useDeleteWatchlistItem();
  const [symbol, setSymbol] = useState<string | null>(null);
  const close = () => {
    del.reset();
    setSymbol(null);
  };
  const dialog =
    symbol === null ? null : (
      <ConfirmDialog
        title={`Remove ${symbol}?`}
        body={`Remove ${symbol} from the watchlist? Stored history for ${symbol} is kept.`}
        confirmLabel="Remove"
        destructive
        pending={del.isPending}
        error={del.error === null ? null : problemText(del.error, "Could not remove the ticker.")}
        onCancel={close}
        onConfirm={() =>
          del.mutate(symbol, {
            onSuccess: () => {
              void qc.invalidateQueries({ queryKey: ["rankings"] });
              toast(`Removed ${symbol} from the watchlist`);
              setSymbol(null);
            },
          })
        }
      />
    );
  return { request: setSymbol, dialog };
}

function ManageList({ watchlist, group, search }: { watchlist: WatchlistResponse; group: string; search: string }) {
  const remove = useRemove();
  const setGroups = useSetItemGroups();
  const [editing, setEditing] = useState<string | null>(null);
  const headingId = useId();
  const failure = setGroups.error;
  const nameOf = new Map(watchlist.groups.map((g) => [g.slug, g.name] as const));
  const items = watchlist.items.filter((i) => (group === "" || i.groups.includes(group)) && matches(search, i.symbol, i.name));
  return (
    <section aria-labelledby={headingId} className="wl__manage">
      <h2 id={headingId} className="wl__h2">
        Tickers ({formatInteger(items.length)})
      </h2>
      <p className="wl__hint">Follows the list chips and the search above.</p>
      {failure === null ? null : <p role="alert" className="wl__error">{problemText(failure, "Could not save the change.")}</p>}
      {remove.dialog}
      <ul aria-label="Manage tickers" className="wl__list">
        {items.map((item) => {
          const open = editing === item.symbol;
          return (
            <li key={item.symbol}>
              <Link to={`/ticker/${item.symbol}`} className="mono">
                {item.symbol}
              </Link>{" "}
              <span className="wl__name">{item.name}</span>
              <span className="wl__member-of">
                {item.groups.length === 0 ? "No list" : item.groups.map((slug) => nameOf.get(slug) ?? slug).join(", ")}
              </span>
              <button
                type="button"
                className="btn btn--quiet"
                aria-expanded={open}
                aria-label={`Edit lists for ${item.symbol}`}
                onClick={() => setEditing(open ? null : item.symbol)}
              >
                Edit lists
              </button>
              <RemoveButton symbol={item.symbol} onRemove={remove.request} />
              {open ? (
                <span className="wl__groups">
                  {watchlist.groups.map((g) => {
                    const checked = item.groups.includes(g.slug);
                    return (
                      <label key={g.slug}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setGroups.mutate(
                              {
                                symbol: item.symbol,
                                groups: checked ? item.groups.filter((s) => s !== g.slug) : [...item.groups, g.slug],
                              },
                              { onSuccess: () => toast(`Updated the lists of ${item.symbol}`) },
                            )
                          }
                        />{" "}
                        {g.name}
                      </label>
                    );
                  })}
                </span>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
