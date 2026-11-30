// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { StaleBanner } from "./StaleBanner";

describe("StaleBanner (DESIGN C-15, copy 10.4)", () => {
  it("renders nothing when fresh or pending", () => {
    const { container, rerender } = render(<StaleBanner staleness={{ kind: "fresh" }} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<StaleBanner staleness={{ kind: "pending" }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("explains a behind payload", () => {
    render(<StaleBanner staleness={{ kind: "behind", showing: "2026-11-12", latest: "2026-11-13" }} />);
    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent("These results are not from the latest session.");
    expect(banner).toHaveTextContent(
      "Showing 2026-11-12. The latest completed session is 2026-11-13. A run may be late or may have failed. See Runs.",
    );
    expect(screen.getByRole("link", { name: "Runs" })).toHaveAttribute("href", "/runs");
  });

  it("explains a failed run", () => {
    render(<StaleBanner staleness={{ kind: "run_failed", showing: "2026-11-12" }} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "The latest run failed.Showing the last good result from 2026-11-12. Nothing from the failed run was published.",
    );
  });

  it("explains a run in progress with the current step", () => {
    render(<StaleBanner staleness={{ kind: "run_in_progress", showing: "2026-11-12", step: "scoring" }} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "A run is in progress.Showing 2026-11-12 until the new run is published. Current step: scoring.",
    );
  });

  it("explains unknown freshness", () => {
    render(<StaleBanner staleness={{ kind: "unknown" }} />);
    expect(screen.getByRole("status")).toHaveTextContent("Data freshness unknown.The status service did not answer.");
  });
});
