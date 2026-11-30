// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useEffect, useRef, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router";
import { LICENSE_NOTICE, PROJECT_STATEMENT } from "../App";
import { APP_VERSION, LICENSE_URL, PRODUCT_NAME } from "../lib/appInfo";
import { nextTheme, prefersLightScheme, resolveTheme, themeToggleLabel } from "../lib/theme";
import { useUiStore } from "../store/ui";
import { Glyph } from "./Glyph";

const NAV_ITEMS: ReadonlyArray<{ to: string; label: string }> = [
  { to: "/", label: "Today" },
  { to: "/watchlist", label: "Watchlist" },
  { to: "/track-record", label: "Track record" },
  { to: "/runs", label: "Runs" },
  { to: "/settings", label: "Settings" },
];

/** Applies the chosen theme to <html data-theme>, following the OS when "system". */
function useApplyTheme(): void {
  const theme = useUiStore((s) => s.theme);
  useEffect(() => {
    const apply = () => {
      document.documentElement.dataset.theme = resolveTheme(theme, prefersLightScheme());
    };
    apply();
    if (theme !== "system" || typeof window.matchMedia !== "function") return undefined;
    const query = window.matchMedia("(prefers-color-scheme: light)");
    query.addEventListener("change", apply);
    return () => query.removeEventListener("change", apply);
  }, [theme]);
}

/** After a client-side navigation, move focus to the new page's h1 (not on first render). */
function useRouteFocus(): void {
  const { pathname } = useLocation();
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    document.querySelector<HTMLElement>("#main h1")?.focus();
  }, [pathname]);
}

function ThemeToggle() {
  const theme = useUiStore((s) => s.theme);
  const setTheme = useUiStore((s) => s.setTheme);
  return (
    <button type="button" className="btn btn--quiet shell__theme" aria-label={themeToggleLabel(theme)} onClick={() => setTheme(nextTheme(theme))}>
      <Glyph shape="circle" />
    </button>
  );
}

/** DESIGN C-13. Renders immediately and never waits on data. */
export function AppShell({ children }: { children: ReactNode }) {
  useApplyTheme();
  useRouteFocus();
  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      <header className="shell__header">
        <span className="shell__product">{PRODUCT_NAME}</span>
        <nav aria-label="Primary" className="shell__nav">
          {NAV_ITEMS.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.to === "/"} className="shell__navlink">
              {item.label}
            </NavLink>
          ))}
        </nav>
        <ThemeToggle />
      </header>
      <main id="main" className="shell__main">
        {children}
      </main>
      <footer className="shell__footer">
        <p>{LICENSE_NOTICE}</p>
        <p>{PROJECT_STATEMENT}</p>
        <p>
          <a href={LICENSE_URL}>License</a> <span className="mono">Version {APP_VERSION}</span>
        </p>
      </footer>
    </div>
  );
}
