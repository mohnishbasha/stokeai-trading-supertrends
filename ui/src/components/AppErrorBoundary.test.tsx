// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { AppErrorBoundary } from "./AppErrorBoundary";

let shouldThrow = true;
function Bomb() {
  if (shouldThrow) throw new Error("render failed");
  return <p>Recovered</p>;
}

function Harness() {
  const [n] = useState(0);
  return (
    <AppErrorBoundary>
      <Bomb key={n} />
    </AppErrorBoundary>
  );
}

describe("AppErrorBoundary", () => {
  it("renders an ErrorState with Retry instead of a blank screen, and recovers", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    shouldThrow = true;
    render(<Harness />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("This screen could not be shown");
    expect(alert).toHaveTextContent("Something in the interface failed. Retry, or reload the page.");
    shouldThrow = false;
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(screen.getByText("Recovered")).toBeInTheDocument();
    vi.restoreAllMocks();
  });
});
