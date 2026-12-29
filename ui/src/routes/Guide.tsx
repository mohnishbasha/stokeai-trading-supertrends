// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Link } from "react-router";
import { Disclaimer } from "../components/Disclaimer";
import { GUIDE_LINK_TEXT } from "../lib/trades";
import { Page } from "./page";
import "../styles/trades.css";

/**
 * In-app copy of docs/RISK_AND_TRADING.md (ADR-136, DESIGN C-61). The UI has no markdown
 * renderer, so this page mirrors the doc by hand; Guide.test.tsx fails when headings or key
 * numbers drift from the doc, and TS-TRD-060 ties the doc to the config and settings.
 */
export function Guide() {
  return (
    <Page title={GUIDE_LINK_TEXT}>
      <article className="guide">
        <p>
          This guide explains, in plain language, how Super Trends handles risk
          when it picks tickers and how the optional paper trading feature
          enters and exits simulated trades.
        </p>
        <p>
          Super Trends is a research and education tool. It is not investment
          advice, and it is not a broker. Paper trades are simulated trades on
          an Alpaca paper account. No real money is involved.
        </p>

        <h2>1. Risk in the daily picks</h2>
        <h3>Confidence and its deductions</h3>
        <p>
          Every pick shows a confidence value from 0 to 100. It starts as the
          share of factor weight that agrees with the overall score, times 100.
          Then fixed deductions apply:
        </p>
        <table className="table" aria-label="Confidence deductions">
          <thead>
            <tr>
              <th scope="col">Condition</th>
              <th scope="col">Deduction</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>ATR percentile rank above 90 (very volatile right now)</td>
              <td className="mono">15</td>
            </tr>
            <tr>
              <td>Any input data degraded</td>
              <td className="mono">10</td>
            </tr>
            <tr>
              <td>
                Weekly Supertrend direction disagrees with the daily direction
              </td>
              <td className="mono">10</td>
            </tr>
            <tr>
              <td>Ripster cloud stack points against the daily Supertrend</td>
              <td className="mono">10</td>
            </tr>
            <tr>
              <td>Event risk (for example earnings within 5 trading days)</td>
              <td className="mono">10</td>
            </tr>
          </tbody>
        </table>
        <p>
          The card lists each deduction that fired, with its reason. Confidence
          is clipped to 0..100.
        </p>

        <h3>The gates a pick must pass (FR-401, FR-402)</h3>
        <p>
          A ticker can only be a <strong>Buy</strong> when all of these hold:
        </p>
        <ul>
          <li>
            display score of at least 65 (shifted by 5 in a risk-off market or
            for weak fundamentals),
          </li>
          <li>daily Supertrend direction is up,</li>
          <li>the close is not below the Ripster 34/50 cloud,</li>
          <li>confidence of at least 50,</li>
          <li>data is not stale,</li>
          <li>average 20-day dollar volume of at least 20,000,000.</li>
        </ul>
        <p>
          A <strong>Sell</strong> mirrors this: display score at most 35, daily
          Supertrend down, close not above the 34/50 cloud, and the same
          confidence, data and liquidity floors. A ticker also needs at least
          250 daily bars of history before it is scored.
        </p>

        <h3>The correlation guard (FR-409)</h3>
        <p>
          At most 3 buys and 2 sells are published each day, and the list is
          never padded. While filling each side, Super Trends skips any
          candidate whose 60-day return correlation with an already selected
          pick is above 0.9. This avoids publishing three versions of the same
          bet.
        </p>

        <h3>The risk evidence on each card</h3>
        <p>
          Each card shows the <strong>invalidation level</strong>: the daily
          Supertrend line (ATR length 10, factor 3.0). The view is wrong if
          price closes below it (above it, for a sell). The card also shows the
          expected one-day move (ATR14), key levels, the event risk flag, and
          the data quality tag.
        </p>

        <h3>What &quot;Sell&quot; means (FR-403)</h3>
        <p>
          &quot;Sell&quot; means bearish: reduce, exit, or avoid. Super Trends
          never recommends short selling, an instrument, a size, or an expiry.
        </p>

        <h2>2. Paper trading (opt-in)</h2>
        <p>
          Paper trading is <strong>off by default</strong>. The owner turns it
          on server-side with <code>SUPERTRENDS_TRADING_ENABLED=true</code> and
          a separate Alpaca <strong>paper</strong> key pair, set as environment
          variables or a Kubernetes Secret. Keys are never entered in the UI,
          never stored in the database, and never logged. The Super Trends API
          token on the <Link to="/settings">Settings</Link> page is not an
          Alpaca key. Orders go only to the Alpaca paper host{" "}
          <code>paper-api.alpaca.markets</code>; any other host is refused.
        </p>
        <p>
          Orders come only from published picks and their deterministic
          evidence. Language model output never decides an order.
        </p>

        <h3>Entry rules</h3>
        <ul>
          <li>
            After a run is published, each published <strong>Buy</strong> gets
            one entry order. A Buy on a ticker the paper account already holds
            is skipped (no pyramiding).
          </li>
          <li>
            The entry is a GTC limit buy with an attached stop (an OTO order).
            If it has not filled by the next daily run, that run cancels it.
          </li>
          <li>
            <strong>Gap guard:</strong> the limit price is the signal close plus
            1.5 x ATR14, so a large gap up does not fill. It is a ceiling, not the
            price paid: when the market opens below it, the order fills at the
            market price. The trade tables show it as "≤ limit (limit, not
            filled)" until the fill comes in.
          </li>
          <li>
            <strong>Catastrophic stop:</strong> the invalidation level minus 1.0
            x ATR14.
          </li>
          <li>
            <strong>Risk sizing (default):</strong> risk 0.5% of account equity
            per trade, divided by (entry minus stop), in whole shares, capped at
            10% of equity. A notional mode (1000 USD per pick) is also
            available.
          </li>
          <li>
            <strong>Caps:</strong> at most 10 open positions, and at most 3 new
            buys per day.
          </li>
          <li>
            A <strong>Sell</strong> pick on a ticker the account does not hold
            is skipped. Short selling is off by default.
          </li>
        </ul>

        <h3>Exit rules</h3>
        <p>Every daily run checks open positions after the close:</p>
        <ul>
          <li>
            <strong>Invalidated:</strong> the daily close is below the
            Supertrend line, or the daily direction flipped. A market sell goes
            out for the next open. Intraday dips that recover by the close do
            not count.
          </li>
          <li>
            <strong>Stop:</strong> the resting catastrophic stop filled.
          </li>
          <li>
            <strong>Sell signal:</strong> a published Sell pick on a ticker the
            account holds.
          </li>
          <li>
            <strong>Time:</strong> the position reached 5 sessions, even if the
            ticker is still a published Buy.
          </li>
          <li>
            <strong>Manual:</strong> the owner ran{" "}
            <code>supertrends trades close --all --yes</code>.
          </li>
        </ul>
        <p>
          The Active trades page shows the same check for each open trade
          before the run, and the journal keeps one entry per executed trade:
          the pick, the plan, the fill, the exit, and the result in R multiples.
        </p>

        <h3>Market hours only</h3>
        <p>
          Every order is sent with extended hours off. The daily run sends its
          orders after the close, so Alpaca holds them for the next regular
          session (9:30 a.m. to 4:00 p.m. ET, or the early close on a half
          day). No order fills in pre-market or after-hours trading. The
          journal flags any fill or exit it sees outside regular hours.
        </p>

        <h3>Optional stop raise</h3>
        <p>
          This is off by default. When the owner turns it on, each daily run
          moves the resting stop of a held trade up to the current Supertrend
          line minus 1.0 x ATR14 (down to the line plus 1.0 x ATR14 for a
          short). The stop only moves toward profit, never back, and it always
          stays on the far side of the last close. It is not moved during the
          day: exits still follow the daily close. Alpaca cannot change the
          stop attached to an entry, so the run cancels that stop and places a
          new one. If the new stop is refused, the old level is placed again.
          The journal keeps the planned stop for risk and R multiple and shows
          the raised stop beside it. This is a paper account setting only; live
          trading is not offered.
        </p>

        <h3>The drawdown breaker</h3>
        <p>
          If paper account equity falls 15% below its peak, the breaker trips.
          No new entries are placed until the owner runs{" "}
          <code>supertrends trades reset-breaker --yes</code>. The{" "}
          <Link to="/trades">Trades</Link> page and the{" "}
          <code>/api/v1/trading/status</code> endpoint show when it has tripped.
        </p>

        <h3>The kill switch</h3>
        <p>
          Setting <code>SUPERTRENDS_TRADING_ENABLED=false</code> stops all new
          orders. Open positions are left alone until the owner runs the
          explicit close command.
        </p>

        <h3>Choices we made, and their limits</h3>
        <ul>
          <li>
            Trading rules live in the server settings and the Helm chart, not in{" "}
            <code>config/scoring.yaml</code>, because they are rules of the
            paper account and do not change any score.
          </li>
          <li>
            Entries are GTC OTO limit orders, cancelled at the next run if
            unfilled.
          </li>
          <li>The time exit applies even if the ticker is still a Buy.</li>
          <li>
            <strong>Gaps fill at the open.</strong> A stop does not protect
            against an overnight gap: if the price opens below the stop, the
            stop fills at the open, which can be much worse than the stop price.
          </li>
        </ul>

        <h2>3. Why there is no promise of profit</h2>
        <p>
          Markets are noisy, the signals are probabilistic, and past results do
          not predict future results. A handful of paper trades says almost
          nothing: the Trades page shows the count n next to every statistic and
          marks &quot;small sample&quot; when n is below 20. We recommend at
          least 50 closed paper trades before drawing any conclusion, and
          comparing the paper win rate with the track record hit rate on the
          same page. Paper fills are simulated and ignore real slippage and
          liquidity.
        </p>

        <h2>4. Disclaimer</h2>
        <p>
          Super Trends is for research and education only. It is not investment
          advice, a recommendation to buy or sell any security, or a
          solicitation. Paper trades are simulated, use no real money, and do
          not represent actual trading. Past performance, real or simulated,
          does not predict future results. You are responsible for your own
          decisions.
        </p>
      </article>
      <Disclaimer />
    </Page>
  );
}
