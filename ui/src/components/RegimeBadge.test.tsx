// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { EventRiskFlag } from "./EventRisk";
import { NarrativeSource } from "./NarrativeSource";
import { RegimeBadge } from "./RegimeBadge";

describe("RegimeBadge", () => {
  it.each([
    ["trending", "Trending"],
    ["ranging", "Ranging"],
    ["transitional", "Transitional"],
  ])("shows %s as a word", (code, word) => {
    render(<RegimeBadge regime={code} />);
    expect(screen.getByText(word)).toBeInTheDocument();
  });

  it("renders nothing without a regime", () => {
    const { container } = render(<RegimeBadge regime={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("EventRiskFlag", () => {
  it("shows the earnings distance when known and the bare flag when not", () => {
    const { rerender } = render(<EventRiskFlag days={3} />);
    expect(screen.getByText("Event risk: earnings in 3 trading days")).toBeInTheDocument();
    rerender(<EventRiskFlag />);
    expect(screen.getByText("Event risk")).toBeInTheDocument();
  });
});

describe("NarrativeSource", () => {
  it("names the model for LLM text and says template otherwise", () => {
    const { rerender } = render(<NarrativeSource narrative={{ text: "x", source: "llm", model: "m-1" }} />);
    expect(screen.getByText("Written by a language model (m-1) from the computed evidence")).toBeInTheDocument();
    rerender(<NarrativeSource narrative={{ text: "x", source: "template", model: null }} />);
    expect(screen.getByText("Template")).toBeInTheDocument();
  });
});
