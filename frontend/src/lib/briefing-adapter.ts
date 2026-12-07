import type { BriefingHistoryItem, BriefingResponse, MarketDataItem, NewsDataItem } from "../types/briefing";

const metadataKeys = [
  "require_cross_collection", "market_collection", "news_collection",
  "macro_news_collection", "interest_collection", "cross_collection",
  "sector_data", "interest_data", "interest_candidates", "agent_status",
  "agent_errors", "agent_attempts", "routing_log", "decision_source",
  "decision", "research_result", "trade_proposal", "summary_commentary",
  "summary_status", "summary_error", "summary_error_status",
  "summary_elapsed_seconds", "summary_model",
] as const;

export class BriefingDataError extends Error {
  constructor() { super("브리핑 응답 형식이 올바르지 않습니다."); this.name = "BriefingDataError"; }
}

function record(value: unknown): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new BriefingDataError();
  return value as Record<string, unknown>;
}
function text(value: unknown): string {
  if (typeof value !== "string") throw new BriefingDataError();
  return value;
}
function finite(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value)) throw new BriefingDataError();
  return value;
}
function array(value: unknown): unknown[] {
  if (!Array.isArray(value)) throw new BriefingDataError();
  return value;
}
function identity(value: unknown): BriefingHistoryItem {
  const row = record(value);
  const id = finite(row.id);
  const created_at = text(row.created_at);
  if (!Number.isSafeInteger(id) || id <= 0 || !Number.isFinite(Date.parse(created_at))) throw new BriefingDataError();
  return { id, created_at };
}
function market(value: unknown): MarketDataItem {
  const row = record(value);
  const ticker = text(row.ticker);
  if (ticker.length !== 6 || !/^[0-9]{4}[0-9A-HJ-NP-TV-Z][0-9]$/.test(ticker)) throw new BriefingDataError();
  const current_price = finite(row.current_price);
  if (current_price <= 0) throw new BriefingDataError();
  return { ...row, ticker, name: text(row.name), current_price,
    month_return: finite(row.month_return), three_month_return: finite(row.three_month_return), year_return: finite(row.year_return) };
}
function news(value: unknown): NewsDataItem {
  const row = record(value);
  const link = text(row.link);
  let url: URL;
  try { url = new URL(link); } catch { throw new BriefingDataError(); }
  if (!["http:", "https:"].includes(url.protocol)) throw new BriefingDataError();
  return { source: text(row.source), title: text(row.title), link,
    ...(typeof row.market_score === "number" && Number.isFinite(row.market_score) ? { market_score: row.market_score } : {}),
    ...(Array.isArray(row.matched_keywords) && row.matched_keywords.every((v) => typeof v === "string") ? { matched_keywords: row.matched_keywords as string[] } : {}),
    ...(typeof row.is_market_related === "boolean" ? { is_market_related: row.is_market_related } : {}) };
}
export function adaptBriefing(value: unknown): BriefingResponse {
  const row = record(value);
  const metadata: Record<string, unknown> = {};
  for (const key of metadataKeys) {
    if (Object.prototype.hasOwnProperty.call(row, key)) metadata[key] = row[key];
  }
  return { ...identity(row), market_data: array(row.market_data).map(market),
    news_data: array(row.news_data).map(news), macro_analysis: text(row.macro_analysis),
    sector_analysis: text(row.sector_analysis), interest_analysis: text(row.interest_analysis),
    ai_summary: text(row.ai_summary), metadata };
}
export function adaptHistory(value: unknown): BriefingHistoryItem[] {
  return array(value).map(identity);
}
