// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const ui = resolve(__dirname, "../..");
const favicon = readFileSync(resolve(ui, "public/favicon.svg"), "utf-8");
const indexHtml = readFileSync(resolve(ui, "index.html"), "utf-8");

describe("TS-UI-913 unit_ui_favicon_svg_served_from_the_shell_and_follows_the_color_scheme", () => {
  it("index.html links the SVG favicon", () => {
    expect(indexHtml).toMatch(/<link rel="icon" type="image\/svg\+xml" href="\/favicon\.svg"\s*\/?>/);
  });

  it("the favicon is a self-contained SVG with no external references", () => {
    expect(favicon.trimStart().startsWith("<svg")).toBe(true);
    expect(favicon).not.toMatch(/href=|url\(|@import|<script/i);
  });

  it("uses the light theme moss tile and switches to the dark theme colors when the OS is dark", () => {
    expect(favicon.toUpperCase()).toContain("#417226");
    expect(favicon).toMatch(/@media\s*\(prefers-color-scheme:\s*dark\)/);
    expect(favicon.toUpperCase()).toContain("#B4DD93");
  });
});
