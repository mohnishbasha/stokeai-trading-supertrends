---
name: daily-brief
description: Fetch today's Super Trends picks from a running instance and summarize them faithfully, with the disclaimer. Informational only; never trades or sizes positions.
---

# daily-brief

Prints the latest published picks (up to 5 buys and 5 sells) from a running Super Trends
instance with `supertrends --api-url <url> today`: each pick's score, band, confidence,
Supertrend state, invalidation level, and narrative, then the nearest misses and the disclaimer.

## Usage

```bash
SUPERTRENDS_API_URL=http://localhost:8080 .agent/skills/daily-brief/run.sh
.agent/skills/daily-brief/run.sh --json             # the API body (GET /recommendations/latest)
.agent/skills/daily-brief/run.sh --date 2026-11-30  # a past trading day
```

`SUPERTRENDS_API_URL` defaults to `http://localhost:8080` (`make demo` serves on 8090). The
skill only reads, so it needs no token. A non-zero exit means the instance is unreachable or has
no published run yet (`404 no-published-run`); say so instead of guessing.

The same data is available as the MCP tool `supertrends_recommend` (`supertrends mcp`, or
`POST /mcp`); prefer the tool when the harness has the Super Trends MCP server configured.

## How to summarize

- Report only what the output says: tickers, side, display score and band, confidence,
  invalidation level, and the reasons given in the narrative. Keep the run date and say when the
  run is not today's (for example after a holiday).
- Keep buys and sells apart, in the published rank order. If a side has no picks, say so; do not
  promote a nearest miss to a pick.
- Mention the invalidation level with every pick you mention.
- End every summary with the disclaimer exactly as printed, unchanged.

## What not to do

- Do not place, suggest placing, or simulate trades, and do not call any brokerage tool. The
  owner's opt-in paper trading (ADR-136) runs on the server only; an agent never starts,
  changes, or closes a paper trade.
- Do not size positions, set allocations, or suggest stop or target levels beyond the published
  invalidation level.
- Do not tailor the picks to the user's finances, holdings, or goals, and do not call them
  advice.
- Do not change scores, ranks, or bands, add tickers the run did not publish, or predict returns.
- Do not run `supertrends run` or the `supertrends_run` tool from this skill.
