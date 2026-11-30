// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { ReactElement } from "react";
import { render } from "@testing-library/react";
import { seriousViolations, THEMES } from "../test/axe";
import { Badge, BandBadge } from "./Badge";
import { Button } from "./Button";
import { Card } from "./Card";
import { DataQualityTag } from "./DataQualityTag";
import { Disclaimer } from "./Disclaimer";
import { EmptyState } from "./EmptyState";
import { ErrorState } from "./ErrorState";
import { FactorBar } from "./FactorBar";
import { LevelList } from "./LevelList";
import { ScoreDial } from "./ScoreDial";
import { Skeleton } from "./Skeleton";
import { TrendRibbon } from "./TrendRibbon";

const noop = () => undefined;

const cases: Array<[string, ReactElement]> = [
  ["Button primary", <Button key="b1" label="Run now" variant="primary" onClick={noop} />],
  ["Button disabled", <Button key="b2" label="Run now" disabled disabledReason="A run is in progress" />],
  ["Button loading", <Button key="b3" label="Run now" loading />],
  ["Card", <Card key="c1" heading="Market regime">Body</Card>],
  ["Card loading", <Card key="c2" heading="Market regime" loading>Body</Card>],
  ["Card stale", <Card key="c3" heading="Picks" staleNote="Data as of 2026-11-12">Body</Card>],
  ["Badge buy", <Badge key="g1" kind="buy" label="Buy" />],
  ["Badge sell", <Badge key="g2" kind="sell" label="Sell" />],
  ["BandBadge", <BandBadge key="g3" band="Neutral, leaning up" />],
  ["ScoreDial", <ScoreDial key="d1" score={78.4} band="Buy" />],
  ["ScoreDial empty", <ScoreDial key="d2" score={null} band={null} />],
  ["ScoreDial loading", <ScoreDial key="d3" score={null} band={null} loading />],
  ["TrendRibbon", <TrendRibbon key="r1" ribbon="DDDDDDDUUU" barsSinceFlip={3} />],
  ["TrendRibbon empty", <TrendRibbon key="r2" ribbon="" />],
  [
    "FactorBar",
    <ul key="f1">
      <FactorBar
        factorId="rsi"
        label="RSI"
        contribution={-4.2}
        score={-40}
        weight={10.5}
        quality="degraded"
        reasons={["RSI 28"]}
        maxAbs={23.4}
      />
    </ul>,
  ],
  [
    "LevelList",
    <LevelList key="l1" invalidation={{ level: 212.4, rule: "close below line" }} expected1dMove={4.1} support={[200]} />,
  ],
  ["LevelList empty", <LevelList key="l2" />],
  ["DataQualityTag", <DataQualityTag key="q1" kind="order_flow" level="daily_estimate" />],
  ["Disclaimer", <Disclaimer key="x1" />],
  ["Disclaimer short", <Disclaimer key="x2" variant="short" />],
  ["EmptyState", <EmptyState key="e1" title="No picks" body="Nothing passed." action={{ label: "Open settings", onClick: noop }} />],
  ["ErrorState", <ErrorState key="e2" title="Failed" detail="Boom" status={500} requestId="r1" onRetry={noop} />],
  ["Skeleton", <Skeleton key="s1" shape="table-row" />],
];

describe("TS-A11Y-014 unit_a11y_base_components_axe_zero_serious_or_critical_in_both_themes", () => {
  afterEach(() => {
    delete document.documentElement.dataset.theme;
  });

  for (const theme of THEMES) {
    it.each(cases)(`${theme}: %s has no serious or critical violations`, async (_name, element) => {
      const { container } = render(<main>{element}</main>);
      expect(await seriousViolations(container, theme)).toEqual([]);
    });
  }
});
