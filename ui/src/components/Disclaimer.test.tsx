// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import { DISCLAIMER_SHORT, DISCLAIMER_TEXT, Disclaimer } from "./Disclaimer";

const design = readFileSync(resolve(__dirname, "../../../docs/DESIGN.md"), "utf8");

describe("Disclaimer (C-09, TS-UI-001, DESIGN 10.1)", () => {
  it("the full text equals the DESIGN 10.1 quote verbatim", () => {
    expect(design).toContain(`> ${DISCLAIMER_TEXT}`);
  });

  it("the short text equals the DESIGN 10.1 short form", () => {
    expect(design).toContain(DISCLAIMER_SHORT);
    expect(DISCLAIMER_SHORT).toBe(
      "Not investment advice. Algorithm output can be wrong. Full disclaimer on the Today screen.",
    );
  });

  it("D: the full variant is a labelled region with an info icon", () => {
    const { container } = render(<Disclaimer />);
    const region = screen.getByRole("region", { name: "Disclaimer" });
    expect(region).toHaveTextContent(DISCLAIMER_TEXT);
    expect(container.querySelector('[data-shape="info"]')).toHaveAttribute("aria-hidden", "true");
  });

  it("D: the payload disclaimer wins when present, since the API owns the wording", () => {
    render(<Disclaimer payloadDisclaimer="Server wording." />);
    expect(screen.getByRole("region", { name: "Disclaimer" })).toHaveTextContent("Server wording.");
  });

  it("E: an empty payload disclaimer falls back to the built-in text", () => {
    render(<Disclaimer payloadDisclaimer="   " />);
    expect(screen.getByRole("region", { name: "Disclaimer" })).toHaveTextContent(DISCLAIMER_TEXT);
  });

  it("D: the short variant", () => {
    render(<Disclaimer variant="short" />);
    const region = screen.getByRole("region", { name: "Disclaimer" });
    expect(region).toHaveTextContent(DISCLAIMER_SHORT);
    expect(region).toHaveClass("disclaimer--short");
  });
});
