// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { toast, useToastStore } from "../store/toast";
import { ConfirmDialog } from "./ConfirmDialog";
import { Toasts } from "./Toast";

afterEach(() => {
  useToastStore.getState().clear();
  vi.useRealTimers();
});

describe("Toast (C-47)", () => {
  it("is an always-mounted polite status region that shows and auto-dismisses a message", () => {
    vi.useFakeTimers();
    render(<Toasts />);
    const region = screen.getByRole("status");
    expect(region).toHaveAttribute("aria-live", "polite");
    act(() => toast("Run published for 2026-11-13"));
    expect(region).toHaveTextContent("Run published for 2026-11-13");
    act(() => void vi.advanceTimersByTime(6100));
    expect(region).not.toHaveTextContent("Run published");
  });

  it("never auto-dismisses an error and can be dismissed by hand", async () => {
    render(<Toasts />);
    act(() => toast("Could not save", "error"));
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.getByText("Could not save")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Dismiss/ }));
    expect(screen.queryByText("Could not save")).not.toBeInTheDocument();
  });
});

describe("ConfirmDialog (C-46)", () => {
  function setup() {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <>
        <button type="button">Opener</button>
        <ConfirmDialog title="Remove X?" body="Body text" confirmLabel="Remove" destructive onConfirm={onConfirm} onCancel={onCancel} />
      </>,
    );
    return { onConfirm, onCancel };
  }

  it("is a labelled modal dialog that focuses Cancel first when destructive", () => {
    setup();
    const dialog = screen.getByRole("dialog", { name: "Remove X?" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(dialog).toHaveAccessibleDescription("Body text");
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
  });

  it("traps Tab inside the dialog", async () => {
    setup();
    const user = userEvent.setup();
    await user.tab();
    expect(screen.getByRole("button", { name: "Remove" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Remove" })).toHaveFocus();
  });

  it("cancels on Escape and confirms on the confirm button", async () => {
    const { onConfirm, onCancel } = setup();
    const user = userEvent.setup();
    await user.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Remove" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});
