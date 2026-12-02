// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { create } from "zustand";

/** DESIGN C-47 Toast queue. Memory only. Errors stay until dismissed. */
export type ToastKind = "success" | "error";
export type ToastItem = { id: number; kind: ToastKind; message: string };

export const TOAST_MS = 6000;

type ToastState = {
  toasts: ToastItem[];
  push: (message: string, kind?: ToastKind) => number;
  dismiss: (id: number) => void;
  clear: () => void;
};

let nextId = 1;

export const useToastStore = create<ToastState>()((set) => ({
  toasts: [],
  push: (message, kind = "success") => {
    const id = nextId++;
    set((s) => ({ toasts: [...s.toasts, { id, kind, message }] }));
    return id;
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
  clear: () => set({ toasts: [] }),
}));

/** Call from anywhere: `toast("Ticker added")`. */
export function toast(message: string, kind: ToastKind = "success"): number {
  return useToastStore.getState().push(message, kind);
}
