// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC

/** The Signals guide (ADR-142). Section ids match `guide_anchor` in the signals API. */
export const SIGNALS_GUIDE_PATH = "/guide/signals";
export const SIGNALS_GUIDE_TITLE = "How the Signals tab works";
export const SIGNALS_NAV_LABEL = "Signals guide";

export type GuideItem = { label: string; text: string };
export type GuideSection = {
  id: string;
  title: string;
  items: readonly GuideItem[];
};

export const STATUS_LABEL: Record<string, string> = {
  ok: "Normal",
  watch: "Watch",
  alert: "Alert",
  info: "Info",
  unavailable: "Not available",
};

/**
 * Mirror of docs/SIGNALS.md, one section per widget. SignalsGuide.test.tsx fails when a title or
 * an item differs from the doc, so the page and the doc cannot drift apart.
 */
export const SIGNALS_GUIDE: readonly GuideSection[] = [
  {
    id: "unusual-volume",
    title: "Unusual volume",
    items: [
      {
        label: "Inputs",
        text: "Daily volume of the stored bars, oldest first. Needs 70 sessions.",
      },
      {
        label: "Formula",
        text: "Ratio is today's volume divided by the 20-session average volume, which includes today. The z-score is today's volume minus the mean of the prior 50 sessions, divided by the standard deviation of the prior 50 sessions, and it is computed for each of the last 20 sessions.",
      },
      {
        label: "Thresholds",
        text: "A day is unusual when its z-score is 2 or more. Today shows Watch at a z-score of 2 and Alert at 3.",
      },
      {
        label: "Limits",
        text: "Super Trends has no news feed, so this cannot say why volume is unusual. Earnings days and index rebalances will flag too.",
      },
    ],
  },
  {
    id: "volatility-squeeze",
    title: "Volatility squeeze",
    items: [
      {
        label: "Inputs",
        text: "Daily high, low and close. Needs 60 sessions.",
      },
      {
        label: "Formula",
        text: "ATR(14) as a percent of the close. Bollinger bandwidth is the upper band minus the lower band, divided by the 20-session average, with bands 2 standard deviations wide. The percentile is the share of earlier bandwidth values in the trailing window (up to 252 sessions) that are strictly below today's.",
      },
      {
        label: "Thresholds",
        text: "A squeeze needs all three: bandwidth percentile of 15 or less, ATR percent below its value 20 sessions ago, and a price change of no more than 5 percent over 20 sessions. A squeeze shows Watch.",
      },
      {
        label: "Limits",
        text: "A squeeze says the range is tight, not which way price will break. With less than a year of bars the percentile ranks over what is stored.",
      },
    ],
  },
  {
    id: "stretched",
    title: "Stretched or crowded check",
    items: [
      {
        label: "Inputs",
        text: "Daily bars. The Supertrend ATR length and factor come from config/scoring.yaml (10 and 3.0). The next resistance is the nearest level above the close from the same support and resistance calculation as Key levels.",
      },
      {
        label: "Formula",
        text: "Distance is the close minus the Supertrend line, divided by the ATR. Also shown: percent above SMA(20) and SMA(50), Wilder RSI(14), percent from the highest high of the last 252 sessions, and bars since the Supertrend last flipped. Reward to risk is the next resistance minus the close, divided by the close minus the Supertrend line. It applies only in an uptrend with a resistance above the close.",
      },
      {
        label: "Thresholds",
        text: "Three flags: more than 2 ATR above the line, RSI above 75, reward to risk below 1.5. One flag shows Watch and two or more show Alert.",
      },
      {
        label: "Limits",
        text: "Display only. It never changes a score or a pick, and it is not a sell signal. The scoring rule for stretch in config/scoring.yaml is separate.",
      },
    ],
  },
  {
    id: "relative-strength",
    title: "Relative strength",
    items: [
      {
        label: "Inputs",
        text: "Daily closes of the ticker and of SPY, on the dates both are stored.",
      },
      {
        label: "Formula",
        text: "Return over 21, 63 and 126 sessions (about 1, 3 and 6 months), and the difference in percentage points from SPY over the same sessions. The chart rebases both to 100 at the start of the last 126 shared sessions.",
      },
      {
        label: "Thresholds",
        text: "Normal when ahead of SPY on every horizon, Watch when behind on every horizon, Info when mixed.",
      },
      {
        label: "Limits",
        text: "Super Trends stores no sector or industry for a ticker, so there is no sector comparison. SPY is the only benchmark.",
      },
    ],
  },
  {
    id: "earnings",
    title: "Earnings",
    items: [
      {
        label: "Inputs",
        text: "The next earnings date and trading days to it, from the fundamentals provider's stored earnings calendar, as the daily run uses them.",
      },
      { label: "Formula", text: "None. The values are shown as stored." },
      {
        label: "Thresholds",
        text: "Watch when earnings are 0 to 5 trading days away. Otherwise Info.",
      },
      {
        label: "Limits",
        text: "The Massive provider has no earnings calendar, so without another source the widget says the dates are not available from the current provider. The last earnings date is not stored.",
      },
    ],
  },
  {
    id: "score-history",
    title: "Score and factor history",
    items: [
      {
        label: "Inputs",
        text: "The stored scores of this ticker in current published runs, and the stored factor contributions of the newest run and of the oldest run in the window.",
      },
      {
        label: "Formula",
        text: "The window is the 30 days up to the newest scored run. It shows the score then and now, the change, the number of band changes between consecutive runs, and the top 3 factors by absolute contribution then and now. New means in the top 3 now and not at the start; dropped is the reverse.",
      },
      { label: "Thresholds", text: "None. The chip is always Info." },
      {
        label: "Limits",
        text: "It reads this system's own runs, not news or text. A ticker with one scored run in the window has no change to show.",
      },
    ],
  },
  {
    id: "price-path",
    title: "Hypothetical price paths",
    items: [
      {
        label: "Inputs",
        text: "The last 252 daily closes (fewer if fewer are stored; at least 60).",
      },
      {
        label: "Formula",
        text: "Take the daily log returns, then draw 2000 paths by sampling those returns with replacement, for 63 and for 126 sessions ahead. At each session the 10th, 50th and 90th percentile of the simulated prices across paths give three scenario lines. The random seed is fixed (1550 plus the horizon), so the same bars always give the same lines.",
      },
      {
        label: "Thresholds",
        text: "None. The chip is always Info and the widget is always labeled hypothetical.",
      },
      {
        label: "Limits",
        text: "This is not a forecast and not a price target. It assumes the next sessions look like the last year and ignores news, earnings and regime change. The three lines are percentiles across many paths, not single paths.",
      },
    ],
  },
  {
    id: "not-available",
    title: "Not available",
    items: [
      { label: "Inputs", text: "None." },
      { label: "Formula", text: "None." },
      { label: "Thresholds", text: "None." },
      {
        label: "Limits",
        text: "Sentiment pulse, attention spike, influencer and insider language, whisper numbers, meme formation, and regulatory and global chatter all need a social data provider. Super Trends uses no X or Twitter data and no new providers for Signals.",
      },
    ],
  },
];

/** Position of an `(x, y)` point inside a 0..1 box, for the small charts. */
export function scaleSeries(
  series: readonly { points: readonly { y: number }[] }[],
  width: number,
  height: number,
): string[] {
  const ys = series.flatMap((s) => s.points.map((p) => p.y));
  if (ys.length === 0) return [];
  const lo = Math.min(...ys);
  const hi = Math.max(...ys);
  const span = hi - lo === 0 ? 1 : hi - lo;
  return series.map((s) => {
    const last = Math.max(s.points.length - 1, 1);
    return s.points
      .map(
        (p, i) =>
          `${((i / last) * width).toFixed(1)},${(height - ((p.y - lo) / span) * height).toFixed(1)}`,
      )
      .join(" ");
  });
}
