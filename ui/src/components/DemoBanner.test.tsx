// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { DEMO_BANNER_TEXT, DemoBanner } from "./DemoBanner";

describe("DemoBanner (DESIGN C-16)", () => {
  it("shows the demo copy in a labelled landmark and cannot be dismissed", () => {
    render(<DemoBanner />);
    const region = screen.getByRole("region", { name: "Demo mode" });
    expect(region).toHaveTextContent("DEMO DATA: synthetic prices, not real markets");
    expect(DEMO_BANNER_TEXT).toBe("DEMO DATA: synthetic prices, not real markets");
    expect(region.querySelector("button")).toBeNull();
    expect(region).toHaveClass("demo-banner");
  });
});
