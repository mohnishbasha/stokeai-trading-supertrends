// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import { FactorBar } from "../components/FactorBar";
import { FactorTable } from "../components/ticker/FactorTable";
import { buildAnalysis } from "../test/fixtures";
import { FACTOR_LABELS, USER_GUIDE_URL, factorGuideUrl } from "./factors";

const guide = readFileSync(resolve(__dirname, "../../../docs/USER_GUIDE.md"), "utf8");
const scoring = readFileSync(resolve(__dirname, "../../../config/scoring.yaml"), "utf8");

function anchorOf(url: string): string {
  expect(url.startsWith(`${USER_GUIDE_URL}#`)).toBe(true);
  return url.slice(url.indexOf("#") + 1);
}

describe("factor links to the user guide (S9-T05, TS-DOC-852)", () => {
  const ids = Object.keys(FACTOR_LABELS);

  it("has a label for every weight in config/scoring.yaml", () => {
    const block = scoring.split(/^weights:\n/m)[1]?.split(/^\S/m)[0] ?? "";
    const weightIds = [...block.matchAll(/^ {2}(\w+):/gm)].map((m) => m[1]);
    expect(weightIds).toHaveLength(12);
    expect([...ids].sort()).toEqual([...weightIds].sort());
  });

  it.each(ids)("the %s link points at an anchor that exists in docs/USER_GUIDE.md", (id) => {
    expect(guide).toContain(`<a id="${anchorOf(factorGuideUrl(id))}"></a>`);
  });

  it("every FactorBar renders a link to its guide section", () => {
    for (const id of ids) {
      const { unmount } = render(
        <ul>
          <FactorBar factorId={id} label={FACTOR_LABELS[id] ?? id} contribution={1} score={10} weight={5} quality="ok" reasons={[]} maxAbs={1} />
        </ul>,
      );
      const link = screen.getByRole("link", { name: /user guide/ });
      expect(link).toHaveAttribute("href", factorGuideUrl(id));
      unmount();
    }
  });

  it("every row of the ticker factor table links to its guide section", () => {
    const analysis = buildAnalysis({
      factors: ids.map((id) => ({ id, score: 10, weight: 8, base_weight: 8, contribution: 0.8, quality: "ok", reasons: [] })),
    });
    render(<FactorTable analysis={analysis} />);
    const links = screen.getAllByRole("link", { name: /user guide/ });
    expect(links).toHaveLength(12);
    for (const f of analysis.factors) {
      expect(guide).toContain(`<a id="${anchorOf(factorGuideUrl(f.id))}"></a>`);
    }
  });
});
