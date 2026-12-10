// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { parseThemeTokens } from "./cssTokens";

describe("lib/cssTokens", () => {
  it("splits custom properties into dark, light and shared blocks", () => {
    const css = `
      /* comment --x: 1 */
      :root, :root[data-theme="dark"] { --bg-0: #000;  --up: #0f0; }
      :root[data-theme="light"] { --bg-0: #FFF; }
      :root { --s-1: 0.25rem; }
    `;
    expect(parseThemeTokens(css)).toEqual({
      dark: { "--bg-0": "#000", "--up": "#0f0" },
      light: { "--bg-0": "#FFF" },
      shared: { "--s-1": "0.25rem" },
    });
  });

  it("ignores blocks that are not :root", () => {
    expect(parseThemeTokens(".btn { --x: 1; }")).toEqual({ dark: {}, light: {}, shared: {} });
  });
});
