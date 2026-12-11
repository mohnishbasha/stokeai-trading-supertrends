# Super Trends extension for Pi

`@stokeai-supertrends/pi-extension` adds Super Trends market analysis to the
[Pi coding agent](https://github.com/badlogic/pi-mono). It registers seven tools that mirror the
Super Trends MCP tools, plus one `/supertrends` slash command. It talks to the Super Trends HTTP API.

> Informational market analysis only. Super Trends places no trades and gives no personalized advice.
>
> The MCP tools are read only, so an agent never trades. The owner's opt-in paper trading on an Alpaca paper account (off by default, ADR-136) runs on the server only, never through these tools.
>
> Every pick or score the extension shows ends with the disclaimer returned by the API.

## Install

From npm, as a Pi package (Pi installs it and loads `dist/index.js`):

```bash
pi install npm:@stokeai-supertrends/pi-extension
# or try it for one run only
pi -e npm:@stokeai-supertrends/pi-extension
```

From a checkout of this repository:

```bash
npm --prefix integrations/pi ci
npm --prefix integrations/pi run build
pi install ./integrations/pi
```

Requires Node 22.12 or newer. The Pi packages (`@earendil-works/pi-agent-core`,
`@earendil-works/pi-coding-agent`) and `typebox` are provided by Pi itself and are peer dependencies.

## Configure

| Variable | Default | Purpose |
|---|---|---|
| `SUPERTRENDS_API_URL` | `http://127.0.0.1:8080` | Base URL of the Super Trends API |
| `SUPERTRENDS_API_TOKEN` | unset | Bearer token for writes (`supertrends_run`, watchlist add and remove) |

Reads need no token. The token is sent only on write requests, is never logged, and is never
included in error messages. Set both in the environment that starts Pi.

## Slash command

| Command | What it does |
|---|---|
| `/supertrends today` | Today's buy and sell picks |
| `/supertrends analyze <ticker>` | Score, factors and narrative for one ticker |
| `/supertrends rank [top]` | The top ranked tickers (default 20, at most 300) |

## Tools

The tool schemas follow ARCHITECTURE section 6.3: dates are `YYYY-MM-DD`, tickers match
`^[A-Za-z][A-Za-z0-9.\-]{0,9}$` and are uppercased before the call, and every object rejects extra
properties.

| Tool | Input | HTTP call |
|---|---|---|
| `supertrends_recommend` | `date?` | `GET /api/v1/recommendations/latest` or `/recommendations?date=` |
| `supertrends_analyze` | `ticker`, `date?` | `GET /api/v1/tickers/{ticker}/analysis` |
| `supertrends_rank` | `date?`, `top?` (1..300, default 20) | `GET /api/v1/rankings` (paged by 200) |
| `supertrends_watchlist` | `action` (`list`, `add`, `remove`), `ticker?`, `groups?` | `GET /api/v1/watchlist`, `POST /watchlist/items`, `DELETE /watchlist/items/{symbol}` |
| `supertrends_status` | none | `GET /api/v1/status` |
| `supertrends_track_record` | `from?`, `to?`, `side?` | `GET /api/v1/track-record` |
| `supertrends_run` | `date?` | `POST /api/v1/runs`, then `GET /api/v1/runs/{id}` every 2 s |

`supertrends_run` streams each run state change through Pi's `onUpdate` until the run is
`published`, `failed` or `superseded`. A closed market returns `market_closed` at once, and a run
already in progress returns `already_running` with its `active_run_id`.

API errors (RFC 9457 problem JSON) are shown as `title: detail`.

## Develop

```bash
npm --prefix integrations/pi ci
npm --prefix integrations/pi run lint
npm --prefix integrations/pi run type-check
npm --prefix integrations/pi run build
npm --prefix integrations/pi run test -- --run --coverage
```

Tests use a mocked `fetch`; no server is needed. Line coverage must stay at or above 70 percent
(`.coverage-thresholds.toml`, checked by `scripts/check_coverage.py`).

## License

PolyForm Noncommercial 1.0.0, see the repository `LICENSE`.
