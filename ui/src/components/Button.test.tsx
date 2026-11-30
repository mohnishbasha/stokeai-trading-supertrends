// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Button } from "./Button";

describe("Button (C-01, TS-UI-001)", () => {
  it("D: renders the label with the variant class and fires onClick", async () => {
    const onClick = vi.fn();
    render(<Button label="Run now" variant="primary" onClick={onClick} />);
    const button = screen.getByRole("button", { name: "Run now" });
    expect(button).toHaveClass("btn", "btn--primary");
    expect(button).toHaveAttribute("type", "button");
    await userEvent.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it.each(["secondary", "quiet", "destructive"] as const)("D: %s variant", (variant) => {
    render(<Button label="Go" variant={variant} />);
    expect(screen.getByRole("button", { name: "Go" })).toHaveClass(`btn--${variant}`);
  });

  it("defaults to the secondary variant and supports submit", () => {
    render(<Button label="Save" type="submit" />);
    const button = screen.getByRole("button", { name: "Save" });
    expect(button).toHaveClass("btn--secondary");
    expect(button).toHaveAttribute("type", "submit");
  });

  it("F: is reachable with the keyboard and activates with Enter and Space", async () => {
    const onClick = vi.fn();
    render(<Button label="Retry" onClick={onClick} />);
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Retry" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    await userEvent.keyboard(" ");
    expect(onClick).toHaveBeenCalledTimes(2);
  });

  it("X: aria-disabled with a visible reason, stays focusable, ignores clicks", async () => {
    const onClick = vi.fn();
    render(
      <Button label="Run now" disabled disabledReason="A run is already in progress" onClick={onClick} />,
    );
    const button = screen.getByRole("button", { name: "Run now" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).not.toBeDisabled();
    expect(button).toHaveAccessibleDescription("A run is already in progress");
    expect(screen.getByText("A run is already in progress")).toBeVisible();
    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("L: replaces the label with Working, keeps the width, ignores clicks", async () => {
    const onClick = vi.fn();
    render(<Button label="Add ticker" loading onClick={onClick} />);
    const button = screen.getByRole("button", { name: "Working" });
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveAttribute("aria-disabled", "true");
    // The original label stays in the layout (hidden) so the width does not change.
    expect(button.querySelector(".btn__label")).toHaveTextContent("Add ticker");
    await userEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("L: accepts a custom working label", () => {
    render(<Button label="Retry" loading loadingLabel="Retrying" />);
    expect(screen.getByRole("button", { name: "Retrying" })).toBeInTheDocument();
  });

  it("joins describedBy with the disabled hint and renders a decorative icon", () => {
    render(
      <>
        <p id="extra">Needs a token</p>
        <Button
          label="Run now"
          describedBy="extra"
          disabled
          disabledReason="No token"
          iconLeft={<svg data-testid="icon" />}
        />
      </>,
    );
    const button = screen.getByRole("button", { name: "Run now" });
    expect(button).toHaveAccessibleDescription("Needs a token No token");
    expect(screen.getByTestId("icon").parentElement).toHaveAttribute("aria-hidden", "true");
  });
});
