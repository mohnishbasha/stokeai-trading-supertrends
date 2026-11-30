// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ErrorState } from "./ErrorState";

describe("ErrorState (C-11, TS-UI-001)", () => {
  it("D: role alert with the problem title, detail, status and request id", () => {
    render(
      <ErrorState
        title="Internal Server Error"
        detail="The database did not answer."
        status={500}
        requestId="req-123"
        onRetry={() => undefined}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Internal Server Error");
    expect(alert).toHaveTextContent("The database did not answer.");
    expect(alert).toHaveTextContent("HTTP 500");
    expect(screen.getByText("Request ID: req-123")).toHaveClass("mono");
  });

  it("E: falls back to the generic sentence when there is no detail", () => {
    render(<ErrorState title="Something went wrong" onRetry={() => undefined} />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The Super Trends API did not return a result.",
    );
    expect(screen.queryByText(/Request ID/)).not.toBeInTheDocument();
    expect(screen.queryByText(/HTTP/)).not.toBeInTheDocument();
  });

  it("F: always offers Retry and calls the handler", async () => {
    const onRetry = vi.fn();
    render(<ErrorState title="Failed" onRetry={onRetry} />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("L: while retrying the button reads Retrying and ignores clicks", async () => {
    const onRetry = vi.fn();
    render(<ErrorState title="Failed" onRetry={onRetry} retrying />);
    const button = screen.getByRole("button", { name: "Retrying" });
    expect(button).toHaveAttribute("aria-busy", "true");
    await userEvent.click(button);
    expect(onRetry).not.toHaveBeenCalled();
  });
});
