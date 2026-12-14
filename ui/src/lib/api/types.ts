// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import type { components } from "../../api/schema";

/** Named aliases over the generated OpenAPI schema (ui/src/api/schema.d.ts). */
export type Schemas = components["schemas"];
export type Pick = Schemas["Pick"];
export type RecommendationsResponse = Schemas["RecommendationsResponse"];
export type RankingsResponse = Schemas["RankingsResponse"];
export type RankingItem = Schemas["RankingItem"];
export type AnalysisResponse = Schemas["AnalysisResponse"];
export type TickerHistoryResponse = Schemas["TickerHistoryResponse"];
export type SignalsResponse = Schemas["SignalsResponse"];
export type SignalWidget = Schemas["SignalWidgetOut"];
export type BarsResponse = Schemas["BarsResponse"];
export type WatchlistResponse = Schemas["WatchlistResponse"];
export type WatchlistItem = Schemas["ItemResponse"];
export type GroupResponse = Schemas["GroupResponse"];
export type RunListItem = Schemas["RunListItem"];
export type RunListResponse = Schemas["RunListResponse"];
export type RunDetail = Schemas["RunDetail"];
export type RunTriggerResponse = Schemas["RunTriggerResponse"];
export type MarketClosedResponse = Schemas["MarketClosedResponse"];
export type ConfigResponse = Schemas["ConfigResponse"];
export type TrackRecordResponse = Schemas["TrackRecordResponse"];
export type TrackRecordPick = Schemas["TrackRecordPick"];
export type TrackRecordStat = Schemas["TrackRecordStat"];
export type TrackRecordDistribution = Schemas["Distribution"];
export type BacktestListResponse = Schemas["BacktestListResponse"];
export type BacktestListItem = Schemas["BacktestListItem"];
export type BacktestDetailResponse = Schemas["BacktestDetailResponse"];
export type BacktestRulesResponse = Schemas["BacktestRulesResponse"];
export type RuleVariant = Schemas["RuleVariantOut"];
export type StatusResponse = Schemas["StatusResponse"];
export type PaperTrade = Schemas["PaperTrade"];
export type TradeListResponse = Schemas["TradeListResponse"];
export type TradeSummaryResponse = Schemas["TradeSummaryResponse"];
export type TradingStatusResponse = Schemas["TradingStatusResponse"];
export type ActiveTrade = Schemas["ActiveTradeOut"];
export type ActiveTradesResponse = Schemas["ActiveTradesResponse"];
export type JournalEntry = Schemas["JournalEntryOut"];
export type JournalEvent = Schemas["JournalEventOut"];
export type JournalResponse = Schemas["JournalResponse"];
export type PickReview = Schemas["PickReview"];
export type RunReview = Schemas["RunReview"];
export type RunReviewsResponse = Schemas["RunReviewsResponse"];
export type TickerReviewResponse = Schemas["TickerReviewResponse"];
export type ScoringReviewResponse = Schemas["ScoringReviewResponse"];
export type ScoringSuggestion = Schemas["ScoringSuggestion"];
