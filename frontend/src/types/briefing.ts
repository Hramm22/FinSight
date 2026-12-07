export type MarketDataItem = {
  ticker: string;
  name: string;
  current_price: number;
  month_return: number;
  three_month_return: number;
  year_return: number;
};

export type NewsDataItem = {
  source: string;
  title: string;
  link: string;
  market_score?: number;
  matched_keywords?: string[];
  is_market_related?: boolean;
};

export type BriefingHistoryItem = { id: number; created_at: string };

export type BriefingResponse = BriefingHistoryItem & {
  market_data: MarketDataItem[];
  news_data: NewsDataItem[];
  macro_analysis: string;
  sector_analysis: string;
  interest_analysis: string;
  ai_summary: string;
  metadata: Record<string, unknown>;
};
