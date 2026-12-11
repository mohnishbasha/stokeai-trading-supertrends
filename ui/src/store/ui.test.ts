// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import {
  initialUiState,
  TOKEN_STORAGE_KEY,
  TOKEN_WARNING,
  tokenStatusText,
  UI_STORAGE_KEY,
  useUiStore,
} from "./ui";

function storedAnywhere(value: string): boolean {
  for (let i = 0; i < localStorage.length; i += 1) {
    const key = localStorage.key(i);
    if (key !== null && (localStorage.getItem(key) ?? "").includes(value)) return true;
  }
  return false;
}

describe("TS-UI-003 unit_ui_store_theme_selected_date_token_persistence_rules", () => {
  it("defaults to the light theme, no selected date, no token in memory, no overlays", () => {
    const s = useUiStore.getState();
    expect(s.theme).toBe("light");
    expect(s.selectedDate).toBeNull();
    expect(s.token).toBeNull();
    expect(s.tokenStorage).toBe("memory");
    expect(s.tokenWarningAcknowledged).toBe(false);
    expect(s.overlays).toEqual({});
  });

  it("persists the theme and the overlay toggles", () => {
    useUiStore.getState().setTheme("light");
    useUiStore.getState().setOverlay("supertrend", false);
    const saved = JSON.parse(localStorage.getItem(UI_STORAGE_KEY) ?? "{}") as { state: Record<string, unknown> };
    expect(saved.state.theme).toBe("light");
    expect(saved.state.overlays).toEqual({ supertrend: false });
  });

  it("rehydrates the persisted theme", async () => {
    localStorage.setItem(UI_STORAGE_KEY, JSON.stringify({ state: { theme: "system", overlays: { ema: true } }, version: 0 }));
    await useUiStore.persist.rehydrate();
    expect(useUiStore.getState().theme).toBe("system");
    expect(useUiStore.getState().overlays).toEqual({ ema: true });
  });

  it("keeps the selected date in memory only", () => {
    useUiStore.getState().setSelectedDate("2026-11-12");
    expect(useUiStore.getState().selectedDate).toBe("2026-11-12");
    expect(storedAnywhere("2026-11-12")).toBe(false);
  });

  it("holds a token in memory by default and never writes it to storage", () => {
    useUiStore.getState().setToken("secret-token-1");
    expect(useUiStore.getState().token).toBe("secret-token-1");
    expect(useUiStore.getState().tokenStorage).toBe("memory");
    expect(storedAnywhere("secret-token-1")).toBe(false);
    expect(tokenStatusText(useUiStore.getState())).toBe("Token set (memory only)");
  });

  it("refuses to store a token in the browser before the warning is acknowledged", () => {
    useUiStore.getState().setToken("secret-token-2", { remember: true });
    expect(useUiStore.getState().tokenStorage).toBe("memory");
    expect(storedAnywhere("secret-token-2")).toBe(false);
  });

  it("stores the token in local storage only after the warning is acknowledged", () => {
    useUiStore.getState().acknowledgeTokenWarning();
    useUiStore.getState().setToken("secret-token-3", { remember: true });
    expect(useUiStore.getState().tokenStorage).toBe("local");
    expect(localStorage.getItem(TOKEN_STORAGE_KEY)).toBe("secret-token-3");
    expect(tokenStatusText(useUiStore.getState())).toBe("Token set (stored in this browser)");
    // The UI blob never carries the token.
    expect(localStorage.getItem(UI_STORAGE_KEY) ?? "").not.toContain("secret-token-3");
  });

  it("removes a stored token when switching back to memory and when cleared", () => {
    useUiStore.getState().acknowledgeTokenWarning();
    useUiStore.getState().setToken("secret-token-4", { remember: true });
    useUiStore.getState().setToken("secret-token-5");
    expect(localStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull();
    useUiStore.getState().clearToken();
    expect(useUiStore.getState().token).toBeNull();
    expect(tokenStatusText(useUiStore.getState())).toBe("No token set");
    useUiStore.getState().acknowledgeTokenWarning();
    useUiStore.getState().setToken("secret-token-6", { remember: true });
    useUiStore.getState().clearToken();
    expect(localStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull();
  });

  it("treats an empty token as clearing it", () => {
    useUiStore.getState().setToken("secret-token-7");
    useUiStore.getState().setToken("   ");
    expect(useUiStore.getState().token).toBeNull();
  });

  it("restores a previously stored token on start", () => {
    localStorage.setItem(TOKEN_STORAGE_KEY, "secret-token-8");
    const s = initialUiState();
    expect(s.token).toBe("secret-token-8");
    expect(s.tokenStorage).toBe("local");
    expect(s.tokenWarningAcknowledged).toBe(true);
  });

  it("states the storage warning verbatim", () => {
    expect(TOKEN_WARNING).toBe(
      "Stored tokens persist in this browser's local storage. Anyone with access to this browser can use them. Leave unchecked on shared computers.",
    );
  });
});
