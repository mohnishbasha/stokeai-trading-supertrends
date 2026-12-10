// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { nextTheme, resolveTheme, themeToggleLabel } from "./theme";

describe("theme helpers", () => {
  it("cycles dark, light, system", () => {
    expect(nextTheme("dark")).toBe("light");
    expect(nextTheme("light")).toBe("system");
    expect(nextTheme("system")).toBe("dark");
  });

  it("resolves system from the color scheme preference", () => {
    expect(resolveTheme("dark", true)).toBe("dark");
    expect(resolveTheme("light", false)).toBe("light");
    expect(resolveTheme("system", true)).toBe("light");
    expect(resolveTheme("system", false)).toBe("dark");
  });

  it("labels the toggle with the current and next theme", () => {
    expect(themeToggleLabel("dark")).toBe("Theme: dark. Activate to switch to light.");
    expect(themeToggleLabel("system")).toBe("Theme: system. Activate to switch to dark.");
  });
});
