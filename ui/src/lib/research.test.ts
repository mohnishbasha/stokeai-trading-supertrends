// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { researchLinks } from "./research";

describe("researchLinks (TS-UI-926)", () => {
  it("builds the Yahoo Finance quote and Morningstar search URLs", () => {
    expect(researchLinks("NVDA")).toEqual([
      { id: "yahoo", label: "Yahoo Finance", href: "https://finance.yahoo.com/quote/NVDA" },
      { id: "morningstar", label: "Morningstar", href: "https://www.morningstar.com/search?query=NVDA" },
    ]);
  });

  it("trims, uppercases and URL-encodes the symbol", () => {
    const [yahoo, morningstar] = researchLinks(" brk.b ");
    expect(yahoo?.href).toBe("https://finance.yahoo.com/quote/BRK.B");
    expect(morningstar?.href).toBe("https://www.morningstar.com/search?query=BRK.B");
    const [y2, m2] = researchLinks("a&b/c?d#e");
    expect(y2?.href).toBe("https://finance.yahoo.com/quote/A%26B%2FC%3FD%23E");
    expect(m2?.href).toBe("https://www.morningstar.com/search?query=A%26B%2FC%3FD%23E");
  });
});
