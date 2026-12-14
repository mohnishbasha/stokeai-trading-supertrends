// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Route, Routes } from "react-router";
import { AppErrorBoundary } from "../components/AppErrorBoundary";
import { AppShell } from "../components/AppShell";
import { Demo } from "./Demo";
import { Guide } from "./Guide";
import { NotFound } from "./NotFound";
import { Runs } from "./Runs";
import { SignalsGuide } from "./SignalsGuide";
import { Settings } from "./Settings";
import { Ticker } from "./Ticker";
import { Today, TodayForDate } from "./Today";
import { TrackRecord } from "./TrackRecord";
import { ActiveTrades } from "./ActiveTrades";
import { TradeJournal } from "./TradeJournal";
import { Trades } from "./Trades";
import { Watchlist } from "./Watchlist";
import { SIGNALS_GUIDE_PATH } from "../lib/signals";
import { GUIDE_PATH } from "../lib/trades";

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
          <Route path="/trades" element={<Trades />} />
          <Route path="/trades/active" element={<ActiveTrades />} />
          <Route path="/trades/journal" element={<TradeJournal />} />
          <Route path="/runs" element={<Runs />} />
          <Route path={GUIDE_PATH} element={<Guide />} />
          <Route path={SIGNALS_GUIDE_PATH} element={<SignalsGuide />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/demo" element={<Demo />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </AppErrorBoundary>
    </AppShell>
  );
}
