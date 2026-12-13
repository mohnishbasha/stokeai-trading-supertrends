<!-- SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 -->
<!-- Copyright 2026 Serverless Ventures LLC -->

# How risk and paper trades work

This guide explains, in plain language, how Super Trends handles risk when it picks tickers and
how the optional paper trading feature enters and exits simulated trades. The in-app page
`/guide/risk-and-trades` shows the same content. A unit test (TS-TRD-060) checks every number in
this guide against `config/scoring.yaml` and the server settings defaults, so the guide cannot
quietly drift from the code.

Super Trends is a research and education tool. It is not investment advice, and it is not a
broker. Paper trades are simulated trades on an Alpaca paper account. No real money is involved.

## 1. Risk in the daily picks

### Confidence and its deductions

Every pick shows a confidence value from 0 to 100. It starts as the share of factor weight that
agrees with the overall score, times 100. Then fixed deductions apply:

| Condition | Deduction |
|---|---|
| ATR percentile rank above 90 (very volatile right now) | 15 |
| Any input data degraded | 10 |
| Weekly Supertrend direction disagrees with the daily direction | 10 |
| Ripster cloud stack points against the daily Supertrend | 10 |
| Event risk (for example earnings within 5 trading days) | 10 |

The card lists each deduction that fired, with its reason. Confidence is clipped to 0..100.

### The gates a pick must pass (FR-401, FR-402)

A ticker can only be a **Buy** when all of these hold:

- display score of at least 65 (shifted by 5 in a risk-off market or for weak fundamentals),
- daily Supertrend direction is up,
- the close is not below the Ripster 34/50 cloud,
- confidence of at least 50,
- data is not stale,
- average 20-day dollar volume of at least 20,000,000.

A **Sell** mirrors this: display score at most 35, daily Supertrend down, close not above the
34/50 cloud, and the same confidence, data and liquidity floors. A ticker also needs at least
250 daily bars of history before it is scored.

### The correlation guard (FR-409)

At most 3 buys and 2 sells are published each day, and the list is never padded. While filling
each side, Super Trends skips any candidate whose 60-day return correlation with an already
selected pick is above 0.9. This avoids publishing three versions of the same bet.

### The risk evidence on each card

Each card shows the **invalidation level**: the daily Supertrend line (ATR length 10, factor
3.0). The view is wrong if price closes below it (above it, for a sell). The card also shows the
expected one-day move (ATR14), key levels, the event risk flag, and the data quality tag.

### What "Sell" means (FR-403)

"Sell" means bearish: reduce, exit, or avoid. Super Trends never recommends short selling, an
instrument, a size, or an expiry.

## 2. Paper trading (opt-in)

Paper trading is **off by default**. The owner turns it on server-side with
`SUPERTRENDS_TRADING_ENABLED=true` and a separate Alpaca **paper** key pair, set as environment
variables or a Kubernetes Secret. Keys are never entered in the UI, never stored in the database,
and never logged. The Super Trends API token on the Settings page is not an Alpaca key. Orders go
only to the Alpaca paper host `paper-api.alpaca.markets`; any other host is refused.

Orders come only from published picks and their deterministic evidence. Language model output
never decides an order.

### Entry rules

- After a run is published, each published **Buy** gets one entry order. A Buy on a ticker the
  paper account already holds is skipped (no pyramiding).
- The entry is a GTC limit buy with an attached stop (an OTO order). If it has not filled by the
  next daily run, that run cancels it.
- **Gap guard:** the limit price is the signal close plus 1.5 x ATR14, so a large gap up does not
  fill.
- **Catastrophic stop:** the invalidation level minus 1.0 x ATR14.
- **Risk sizing (default):** risk 0.5% of account equity per trade, divided by (entry minus
  stop), in whole shares, capped at 10% of equity. A notional mode (1000 USD per pick) is also
  available.
- **Caps:** at most 10 open positions, and at most 3 new buys per day.
- A **Sell** pick on a ticker the account does not hold is skipped. Short selling is off by
  default.

### Exit rules

Every daily run checks open positions after the close:

- **Invalidated:** the daily close is below the Supertrend line, or the daily direction flipped.
  A market sell goes out for the next open. Intraday dips that recover by the close do not count.
- **Stop:** the resting catastrophic stop filled.
- **Sell signal:** a published Sell pick on a ticker the account holds.
- **Time:** the position reached 5 sessions, even if the ticker is still a published Buy.
- **Manual:** the owner ran `supertrends trades close --all --yes`.

The Active trades page shows the same check for each open trade before the run, and the
journal keeps one entry per executed trade: the pick, the plan,
the fill, the exit, and the result in R multiples.

### Market hours only

Every order is sent with extended hours off. The daily run sends its orders after the close, so
Alpaca holds them for the next regular session (9:30 a.m. to 4:00 p.m. ET, or the early close on a
half day). No order fills in pre-market or after-hours trading. The journal flags any fill or exit
it sees outside regular hours.

### Optional stop raise

This is off by default. When the owner turns it on, each daily run moves the resting stop of a
held trade up to the current Supertrend line minus 1.0 x ATR14 (down to the line plus 1.0 x ATR14
for a short). The stop only moves toward profit, never back, and it always stays on the far side of
the last close. It is not moved during the day: exits still follow the daily close. Alpaca cannot
change the stop attached to an entry, so the run cancels that stop and places a new one. If the new
stop is refused, the old level is placed again. The journal keeps the planned stop for risk and R
multiple and shows the raised stop beside it. This is a paper account setting only; live trading is
not offered.

### The drawdown breaker

If paper account equity falls 15% below its peak, the breaker trips. No new entries are placed
until the owner runs `supertrends trades reset-breaker --yes`. The Trades page and the
`/api/v1/trading/status` endpoint show when it has tripped.

### The kill switch

Setting `SUPERTRENDS_TRADING_ENABLED=false` stops all new orders. Open positions are left alone
until the owner runs the explicit close command.

### Choices we made, and their limits

- Trading rules live in the server settings and the Helm chart, not in `config/scoring.yaml`,
  because they are rules of the paper account and do not change any score.
- Entries are GTC OTO limit orders, cancelled at the next run if unfilled.
- The time exit applies even if the ticker is still a Buy.
- **Gaps fill at the open.** A stop does not protect against an overnight gap: if the price opens
  below the stop, the stop fills at the open, which can be much worse than the stop price.

## 3. Why there is no promise of profit

Markets are noisy, the signals are probabilistic, and past results do not predict future
results. A handful of paper trades says almost nothing: the Trades page shows the count n next to
every statistic and marks "small sample" when n is below 20. We recommend at least 50 closed
paper trades before drawing any conclusion, and comparing the paper win rate with the track
record hit rate on the same page. Paper fills are simulated and ignore real slippage and
liquidity.

## 4. Disclaimer

Super Trends is for research and education only. It is not investment advice, a recommendation
to buy or sell any security, or a solicitation. Paper trades are simulated, use no real money,
and do not represent actual trading. Past performance, real or simulated, does not predict
future results. You are responsible for your own decisions.
