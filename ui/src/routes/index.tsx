// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Route, Routes } from "react-router";
import { AppErrorBoundary } from "../components/AppErrorBoundary";
import { AppShell } from "../components/AppShell";
import { Demo } from "./Demo";
import { NotFound } from "./NotFound";
import { Runs } from "./Runs";
import { Settings } from "./Settings";
import { Ticker } from "./Ticker";
import { Today, TodayForDate } from "./Today";
import { TrackRecord } from "./TrackRecord";
import { Watchlist } from "./Watchlist";

export function AppRoutes() {
  return (
    <AppShell>
      <AppErrorBoundary>
        <Routes>
          <Route path="/" element={<Today />} />
          <Route path="/date/:date" element={<TodayForDate />} />
          <Route path="/ticker/:symbol" element={<Ticker />} />
          <Route path="/watchlist" element={<Watchlist />} />
          <Route path="/track-record" element={<TrackRecord />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/demo" element={<Demo />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </AppErrorBoundary>
    </AppShell>
  );
}
