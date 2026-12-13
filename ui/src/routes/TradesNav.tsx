// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { NavLink } from "react-router";

const LINKS = [
  { to: "/trades", label: "All trades" },
  { to: "/trades/active", label: "Active trades" },
  { to: "/trades/journal", label: "Journal" },
] as const;

/** Sub-navigation between the three paper-trade views (DESIGN C-65). */
export function TradesNav() {
  return (
    <nav aria-label="Paper trades views" className="trades__nav">
      {LINKS.map((l) => (
        <NavLink key={l.to} to={l.to} end className={({ isActive }) => `trades__tab${isActive ? " trades__tab--active" : ""}`}>
          {l.label}
        </NavLink>
      ))}
    </nav>
  );
}
