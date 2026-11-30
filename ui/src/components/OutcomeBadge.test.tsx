// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render } from "@testing-library/react";
import { OutcomeBadge } from "./OutcomeBadge";

describe("OutcomeBadge (TS-UI-025)", () => {
  it.each([
    ["hit", "Hit", "check"],
    ["miss", "Miss", "cross"],
    ["pending", "Pending", "bar"],
  ] as const)("D: %s is a word plus a %s shape", (result, word, shape) => {
    const { container } = render(<OutcomeBadge result={result} />);
    expect(container).toHaveTextContent(word);
    expect(container.querySelector(`[data-shape="${shape}"]`)).not.toBeNull();
  });

  it("D: hit and miss share one class so a miss is never dimmed", () => {
    const hit = render(<OutcomeBadge result="hit" />).container.firstElementChild;
    const miss = render(<OutcomeBadge result="miss" />).container.firstElementChild;
    expect(hit?.className).toBe(miss?.className);
  });
});
