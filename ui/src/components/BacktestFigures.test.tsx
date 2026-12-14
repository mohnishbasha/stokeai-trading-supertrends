// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ReactElement } from "react";
import { render } from "@testing-library/react";
import {
  buildBacktestDetail,
  buildBacktestRules,
  buildTrackRecordStat,
} from "../test/fixtures";
import {
  BacktestBandTable,
  BacktestEquityCurve,
  BacktestRulesTable,
  BacktestStatTile,
} from "./BacktestFigures";
import { BacktestLabel } from "./BacktestLabel";
import { StatTile } from "./StatTile";

/**
 * S6-T04 acceptance: backtest figures are never shown without the "hypothetical" label.
 * Every component exported for backtest figures is listed here with its busiest and emptiest
 * inputs, and each rendering must contain the word.
 */
const detail = buildBacktestDetail();
const band = buildTrackRecordStat({ band: "Buy" });

const figures: Array<[string, () => ReactElement]> = [
  [
    "BacktestStatTile with a value",
    () => (
      <BacktestStatTile label="Hit rate" value="54.0%" n={150} small={false} />
    ),
  ],
  [
    "BacktestStatTile with n = 0",
    () => <BacktestStatTile label="Hit rate" value="0.0%" n={0} small />,
  ],
  [
    "BacktestStatTile small sample",
    () => <BacktestStatTile label="Mean excess" value="+0.4%" n={5} small />,
  ],
  [
    "BacktestEquityCurve with points",
    () => <BacktestEquityCurve points={detail.equity_curve} />,
  ],
  ["BacktestEquityCurve empty", () => <BacktestEquityCurve points={[]} />],
  ["BacktestBandTable", () => <BacktestBandTable stats={[band]} horizon={5} />],
  [
    "BacktestRulesTable",
    () => <BacktestRulesTable rules={buildBacktestRules()} />,
  ],
  [
    "BacktestBandTable with an empty band",
    () => (
      <BacktestBandTable
        stats={[
          buildTrackRecordStat({
            band: "Buy",
            n: 0,
            small_sample: true,
            worst: null,
          }),
        ]}
        horizon={5}
      />
    ),
  ],
];

describe("entry and exit rules comparison (TS-BKT-998)", () => {
  it("H: lists every variant with its metrics, baseline badge, and the disclaimer", () => {
    const { getByRole, container } = render(
      <BacktestRulesTable rules={buildBacktestRules()} />,
    );
    const table = getByRole("table", { name: /hypothetical/i });
    expect(table).toHaveTextContent("E0X0");
    expect(table).toHaveTextContent("Baseline");
    expect(table).toHaveTextContent("37.5%");
    expect(table).toHaveTextContent("-2.12%");
    expect(table).toHaveTextContent("E1X1");
    expect(container).toHaveTextContent("not investment advice");
  });

  it("E: renders nothing when the backtest has no rules comparison", () => {
    const { container } = render(
      <BacktestRulesTable
        rules={buildBacktestRules({ variants: [], signals: 0 })}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("backtest figures are always hypothetical (TS-UI-026)", () => {
  it.each(figures)("D: %s prints the hypothetical label", (_name, make) => {
    const { container } = render(make());
    expect(container).toHaveTextContent(/hypothetical/i);
  });

  it.each(figures.filter(([name]) => !name.startsWith("BacktestStatTile")))(
    "D: %s carries the full strip",
    (_name, make) => {
      const { getByRole } = render(make());
      expect(getByRole("note")).toHaveTextContent(
        "Hypothetical: backtested, not real trading. Entries at the next open, no costs or slippage.",
      );
    },
  );

  it("D: every stat tile in a backtest figure is labeled, and a plain tile is not", () => {
    const { container, rerender } = render(
      <BacktestStatTile label="Hit rate" value="1%" n={1} small />,
    );
    expect(container.querySelector(".hypo-tag")).toHaveTextContent(
      "Hypothetical",
    );
    rerender(<StatTile label="Hit rate" value="1%" n={1} small />);
    expect(container.querySelector(".hypo-tag")).toBeNull();
  });

  it("D: the band table says hypothetical in its caption, name and every figure column", () => {
    const { getByRole, getAllByRole } = render(
      <BacktestBandTable stats={[band]} horizon={5} />,
    );
    const table = getByRole("table");
    expect(table).toHaveAccessibleName(/hypothetical/i);
    const headers = getAllByRole("columnheader").map(
      (h) => h.textContent ?? "",
    );
    expect(
      headers
        .filter((h) => /hit rate|excess/i.test(h))
        .every((h) => /hypothetical/i.test(h)),
    ).toBe(true);
  });

  it("D: the label strip alone", () => {
    const { getByRole } = render(<BacktestLabel />);
    expect(getByRole("note")).toHaveTextContent(/^Hypothetical/);
  });
});
