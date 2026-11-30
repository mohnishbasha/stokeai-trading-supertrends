// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import { Card } from "./Card";
import { EmptyState } from "./EmptyState";
import { ErrorState } from "./ErrorState";

describe("Card (C-02, TS-UI-001)", () => {
  it("D: an article labelled by its heading", () => {
    render(
      <Card as="article" heading="ORCL" headingLevel={3}>
        <p>Body</p>
      </Card>,
    );
    const card = screen.getByRole("article", { name: "ORCL" });
    expect(card).toHaveClass("card");
    expect(screen.getByRole("heading", { level: 3, name: "ORCL" })).toBeInTheDocument();
    expect(screen.getByText("Body")).toBeInTheDocument();
  });

  it("D: defaults to a section with an h2 and supports no padding and list items", () => {
    const { rerender } = render(<Card heading="Panel">x</Card>);
    expect(screen.getByRole("region", { name: "Panel" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2 })).toBeInTheDocument();
    rerender(
      <ul>
        <Card as="li" padding="none">
          y
        </Card>
      </ul>,
    );
    expect(screen.getByRole("listitem")).toHaveClass("card--flush");
  });

  it("L: renders a busy skeleton of the requested height instead of the children", () => {
    const { container } = render(
      <Card heading="Panel" loading skeletonHeight="12rem">
        <p>Body</p>
      </Card>,
    );
    expect(screen.queryByText("Body")).not.toBeInTheDocument();
    expect(container.querySelector(".card")).toHaveAttribute("aria-busy", "true");
    expect(container.querySelector<HTMLElement>(".skeleton")?.style.height).toBe("12rem");
  });

  it("E: renders an EmptyState inside", () => {
    render(
      <Card heading="Runs">
        <EmptyState title="No runs yet" body="Use Run now to create the first run." />
      </Card>,
    );
    expect(screen.getByText("No runs yet")).toBeInTheDocument();
  });

  it("R: renders an ErrorState inside", () => {
    render(
      <Card heading="Runs">
        <ErrorState title="Could not load runs" onRetry={() => undefined} />
      </Card>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load runs");
  });

  it("S: shows a stale strip with an icon and words at the top", () => {
    render(
      <Card heading="ORCL" staleNote="Data for this pick is one session old">
        <p>Body</p>
      </Card>,
    );
    const strip = screen.getByText("Data for this pick is one session old");
    expect(strip.closest(".card__stale")).not.toBeNull();
    expect(strip.closest(".card__stale")?.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });
});
