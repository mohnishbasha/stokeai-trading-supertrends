# Signals tab: how each widget is computed

The Signals tab of a ticker page (`/ticker/:symbol?tab=signals`) shows eight small widgets. They are display only: they use stored daily bars and this system's own runs, never change a score, rank or pick, and use no model text, no X or Twitter data and no new data provider. The in-app copy of this page is at `/guide/signals`.

Every widget is a read of the past. Nothing here is investment advice or a forecast.

## Unusual volume

- **Inputs:** Daily volume of the stored bars, oldest first. Needs 70 sessions.
- **Formula:** Ratio is today's volume divided by the 20-session average volume, which includes today. The z-score is today's volume minus the mean of the prior 50 sessions, divided by the standard deviation of the prior 50 sessions, and it is computed for each of the last 20 sessions.
- **Thresholds:** A day is unusual when its z-score is 2 or more. Today shows Watch at a z-score of 2 and Alert at 3.
- **Limits:** Super Trends has no news feed, so this cannot say why volume is unusual. Earnings days and index rebalances will flag too.

## Volatility squeeze

- **Inputs:** Daily high, low and close. Needs 60 sessions.
- **Formula:** ATR(14) as a percent of the close. Bollinger bandwidth is the upper band minus the lower band, divided by the 20-session average, with bands 2 standard deviations wide. The percentile is the share of earlier bandwidth values in the trailing window (up to 252 sessions) that are strictly below today's.
- **Thresholds:** A squeeze needs all three: bandwidth percentile of 15 or less, ATR percent below its value 20 sessions ago, and a price change of no more than 5 percent over 20 sessions. A squeeze shows Watch.
- **Limits:** A squeeze says the range is tight, not which way price will break. With less than a year of bars the percentile ranks over what is stored.

## Stretched or crowded check

- **Inputs:** Daily bars. The Supertrend ATR length and factor come from config/scoring.yaml (10 and 3.0). The next resistance is the nearest level above the close from the same support and resistance calculation as Key levels.
- **Formula:** Distance is the close minus the Supertrend line, divided by the ATR. Also shown: percent above SMA(20) and SMA(50), Wilder RSI(14), percent from the highest high of the last 252 sessions, and bars since the Supertrend last flipped. Reward to risk is the next resistance minus the close, divided by the close minus the Supertrend line. It applies only in an uptrend with a resistance above the close.
- **Thresholds:** Three flags: more than 2 ATR above the line, RSI above 75, reward to risk below 1.5. One flag shows Watch and two or more show Alert.
- **Limits:** Display only. It never changes a score or a pick, and it is not a sell signal. The scoring rule for stretch in config/scoring.yaml is separate.

## Relative strength

- **Inputs:** Daily closes of the ticker and of SPY, on the dates both are stored.
- **Formula:** Return over 21, 63 and 126 sessions (about 1, 3 and 6 months), and the difference in percentage points from SPY over the same sessions. The chart rebases both to 100 at the start of the last 126 shared sessions.
- **Thresholds:** Normal when ahead of SPY on every horizon, Watch when behind on every horizon, Info when mixed.
- **Limits:** Super Trends stores no sector or industry for a ticker, so there is no sector comparison. SPY is the only benchmark.

## Earnings

- **Inputs:** The next earnings date and trading days to it, from the fundamentals provider's stored earnings calendar, as the daily run uses them.
- **Formula:** None. The values are shown as stored.
- **Thresholds:** Watch when earnings are 0 to 5 trading days away. Otherwise Info.
- **Limits:** The Massive provider has no earnings calendar, so without another source the widget says the dates are not available from the current provider. The last earnings date is not stored.

## Score and factor history

- **Inputs:** The stored scores of this ticker in current published runs, and the stored factor contributions of the newest run and of the oldest run in the window.
- **Formula:** The window is the 30 days up to the newest scored run. It shows the score then and now, the change, the number of band changes between consecutive runs, and the top 3 factors by absolute contribution then and now. New means in the top 3 now and not at the start; dropped is the reverse.
- **Thresholds:** None. The chip is always Info.
- **Limits:** It reads this system's own runs, not news or text. A ticker with one scored run in the window has no change to show.

## Hypothetical price paths

- **Inputs:** The last 252 daily closes (fewer if fewer are stored; at least 60).
- **Formula:** Take the daily log returns, then draw 2000 paths by sampling those returns with replacement, for 63 and for 126 sessions ahead. At each session the 10th, 50th and 90th percentile of the simulated prices across paths give three scenario lines. The random seed is fixed (1550 plus the horizon), so the same bars always give the same lines.
- **Thresholds:** None. The chip is always Info and the widget is always labeled hypothetical.
- **Limits:** This is not a forecast and not a price target. It assumes the next sessions look like the last year and ignores news, earnings and regime change. The three lines are percentiles across many paths, not single paths.

## Not available

- **Inputs:** None.
- **Formula:** None.
- **Thresholds:** None.
- **Limits:** Sentiment pulse, attention spike, influencer and insider language, whisper numbers, meme formation, and regulatory and global chatter all need a social data provider. Super Trends uses no X or Twitter data and no new providers for Signals.
