// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

/**
 * UI state (DESIGN section 9 data layer rules). Server state lives in TanStack Query.
 * Persisted under UI_STORAGE_KEY: theme and overlay toggles. The selected date is memory only.
 * The API token is memory only unless the user acknowledged TOKEN_WARNING and chose to
 * remember it; then it is written to its own key, never into the UI blob.
 */
export type Theme = "dark" | "light" | "system";
export type TokenStorage = "memory" | "local";

export const UI_STORAGE_KEY = "supertrends.ui";
export const TOKEN_STORAGE_KEY = "supertrends.token";
export const TOKEN_WARNING =
  "Stored tokens persist in this browser's local storage. Anyone with access to this browser can use them. Leave unchecked on shared computers.";

export type UiData = {
  theme: Theme;
  selectedDate: string | null;
  token: string | null;
  tokenStorage: TokenStorage;
  tokenWarningAcknowledged: boolean;
  overlays: Record<string, boolean>;
};

export type UiState = UiData & {
  setTheme: (theme: Theme) => void;
  setSelectedDate: (date: string | null) => void;
  acknowledgeTokenWarning: () => void;
  setToken: (token: string, options?: { remember?: boolean }) => void;
  clearToken: () => void;
  setOverlay: (id: string, on: boolean) => void;
};

function storage(): Storage | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

function readStoredToken(): string | null {
  const value = storage()?.getItem(TOKEN_STORAGE_KEY) ?? null;
  return value !== null && value !== "" ? value : null;
}

/** The starting state; a token stored on an earlier visit is restored. */
export function initialUiState(): UiData {
  const stored = readStoredToken();
  return {
    theme: "light",
    selectedDate: null,
    token: stored,
    tokenStorage: stored === null ? "memory" : "local",
    tokenWarningAcknowledged: stored !== null,
    overlays: {},
  };
}

export const useUiStore = create<UiState>()(
  persist(
    (set, get) => ({
      ...initialUiState(),
      setTheme: (theme) => set({ theme }),
      setSelectedDate: (selectedDate) => set({ selectedDate }),
      acknowledgeTokenWarning: () => set({ tokenWarningAcknowledged: true }),
      setToken: (raw, options = {}) => {
        const token = raw.trim();
        if (token === "") {
          get().clearToken();
          return;
        }
        const local = options.remember === true && get().tokenWarningAcknowledged;
        if (local) storage()?.setItem(TOKEN_STORAGE_KEY, token);
        else storage()?.removeItem(TOKEN_STORAGE_KEY);
        set({ token, tokenStorage: local ? "local" : "memory" });
      },
      clearToken: () => {
        storage()?.removeItem(TOKEN_STORAGE_KEY);
        set({ token: null, tokenStorage: "memory" });
      },
      setOverlay: (id, on) => set({ overlays: { ...get().overlays, [id]: on } }),
    }),
    {
      name: UI_STORAGE_KEY,
      storage: createJSONStorage(() => localStorage),
      partialize: (s) => ({ theme: s.theme, overlays: s.overlays }),
    },
  ),
);

/** Reset to the starting state (tests and "sign out" style resets). */
export function resetUiStore(): void {
  useUiStore.setState(initialUiState());
}

/** Settings status line for the token. Never includes the token itself. */
export function tokenStatusText(state: Pick<UiData, "token" | "tokenStorage">): string {
  if (state.token === null) return "No token set";
  return state.tokenStorage === "local" ? "Token set (stored in this browser)" : "Token set (memory only)";
}
