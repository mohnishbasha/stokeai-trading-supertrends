// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useEffect, useRef, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { LICENSE_NOTICE, PROJECT_STATEMENT } from "../App";
import { useDemo } from "../lib/api/demo";
import { APP_VERSION, COPYRIGHT_OWNER, COPYRIGHT_YEAR, LICENSE_URL, PRIVACY_URL, PRODUCT_NAME, TERMS_URL } from "../lib/appInfo";
import { SIGNALS_GUIDE_PATH, SIGNALS_NAV_LABEL } from "../lib/signals";
import { GUIDE_LINK_TEXT, GUIDE_NAV_LABEL, GUIDE_PATH } from "../lib/trades";
import { nextTheme, prefersLightScheme, resolveTheme, themeToggleLabel } from "../lib/theme";
import { useUiStore } from "../store/ui";
import { BuildInfo } from "./BuildInfo";
import { DemoBanner } from "./DemoBanner";
import { Toasts } from "./Toast";
import { Glyph } from "./Glyph";
import { Logo } from "./Logo";

type NavItem = { to: string; label: string; ariaLabel?: string; end?: boolean };
const NAV_ITEMS: readonly NavItem[] = [
  { to: "/", label: "Today" },
  { to: "/watchlist", label: "Watchlist" },
  { to: "/track-record", label: "Track record" },
  { to: "/trades", label: "Trades", end: true },
  { to: "/trades/active", label: "Active trades" },
  { to: "/trades/journal", label: "Journal" },
  { to: "/runs", label: "Runs" },
  { to: GUIDE_PATH, label: "Guide", ariaLabel: GUIDE_NAV_LABEL },
  { to: SIGNALS_GUIDE_PATH, label: SIGNALS_NAV_LABEL },
  { to: "/settings", label: "Settings" },
];
const DEMO_NAV_ITEM: NavItem = { to: "/demo", label: "Demo" };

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

/** DESIGN C-13. Renders immediately and never waits on data; the DemoBanner (C-16) joins in demo mode. */
export function AppShell({ children }: { children: ReactNode }) {
  useApplyTheme();
  useRouteFocus();
  const { isDemo } = useDemo();
  const navItems: readonly NavItem[] = isDemo ? [...NAV_ITEMS, DEMO_NAV_ITEM] : NAV_ITEMS;
  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      {isDemo ? <DemoBanner /> : null}
      <header className="shell__header">
        <Link to="/" className="shell__brand" aria-label={`${PRODUCT_NAME} home`}>
          <Logo />
          <span className="shell__product">{PRODUCT_NAME}</span>
        </Link>
        <nav aria-label="Primary" className="shell__nav">
          {navItems.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.to === "/" || item.end === true} className="shell__navlink" aria-label={item.ariaLabel}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <BuildInfo />
        <ThemeToggle />
      </header>
      <main id="main" className="shell__main">
        {children}
      </main>
      <Toasts />
      <footer className="shell__footer">
        <p>{LICENSE_NOTICE}</p>
        <p>{PROJECT_STATEMENT}</p>
        <p>
          <a href={LICENSE_URL}>License</a> <span className="mono">Version {APP_VERSION}</span>
        </p>
        <nav aria-label="Legal" className="shell__legal">
          <a href={TERMS_URL}>Terms of Use</a>
          <span className="shell__sep" aria-hidden="true">
            ·
          </span>
          <a href={PRIVACY_URL}>Privacy Policy</a>
          <span className="shell__sep" aria-hidden="true">
            ·
          </span>
          <Link to={GUIDE_PATH}>{GUIDE_LINK_TEXT}</Link>
        </nav>
        <p>
          © {COPYRIGHT_YEAR} {COPYRIGHT_OWNER}. All rights reserved.
        </p>
      </footer>
    </div>
  );
}
