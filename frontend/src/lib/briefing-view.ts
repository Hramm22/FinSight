import type { BriefingResponse } from "../types/briefing";

export type Tone = "positive" | "negative" | "warning" | "primary" | "neutral";
export function asRecord(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown> : undefined;
}
function nonempty(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}
function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}
function ticker(value: unknown): value is string {
  return typeof value === "string" && value.length === 6 && /^[0-9]{4}[0-9A-HJ-NP-TV-Z][0-9]$/.test(value);
}
const statuses = {
  success: { label: "SUCCESS", tone: "positive" },
  fallback: { label: "FALLBACK", tone: "warning" },
  partial: { label: "PARTIAL", tone: "warning" },
  error: { label: "ERROR", tone: "negative" },
  no_data: { label: "NO DATA", tone: "neutral" },
  unknown: { label: "UNKNOWN", tone: "neutral" },
} as const;
type Status = keyof typeof statuses;
function status(value: unknown): Status {
  return typeof value === "string" && Object.prototype.hasOwnProperty.call(statuses, value) ? value as Status : "unknown";
}
export function buildOverview(briefing: BriefingResponse) {
  const m = briefing.metadata;
  const raw = asRecord(m.agent_status);
  const errors = asRecord(m.agent_errors);
  const keys = ["macro", "sector", "interest", "summary"] as const;
  const agents = keys.map(key => {
    const result = status(key === "summary" ? m.summary_status : raw?.[key]);
    const error = key === "summary" ? m.summary_error : errors?.[key];
    const state = result === "success" && nonempty(error) ? "unknown" : result;
    return { key, state, ...statuses[state] };
  });
  const successCount = agents.filter(a => a.state === "success").length;
  const knownCount = agents.filter(a => a.state !== "unknown").length;
  const collections = ["news_collection", "market_collection", "interest_collection", "cross_collection"].map(key => status(asRecord(m[key])?.status));
  const complete = successCount === 4 && collections.every(s => s === "success");
  const limited = agents.some(a => ["fallback", "partial", "error", "no_data"].includes(a.state)) || collections.some(s => ["fallback", "partial", "error", "no_data"].includes(s));
  const overall = complete ? { label: "COMPLETE", title: "분석 완료", tone: "positive" as const }
    : limited ? { label: "LIMITED", title: "일부 분석 제한", tone: "warning" as const }
    : { label: "UNVERIFIED", title: "분석 상태 미확인", tone: "neutral" as const };
  const summaryStatus = agents[3].state;
  const commentary = nonempty(m.summary_commentary) ? m.summary_commentary.trim() : "";
  const summary = {
    title: summaryStatus === "success" && commentary ? "시장 흐름을 한눈에." : summaryStatus === "fallback" ? "종합 요약 생성 제한." : "저장된 브리핑 리포트.",
    body: commentary && (summaryStatus === "success" || summaryStatus === "fallback") ? commentary : "확인된 종합 요약이 없습니다. 아래 전체 리포트에서 저장된 내용을 확인할 수 있습니다.",
    note: summaryStatus === "success" && commentary ? "저장된 AI 종합 요약입니다. 분석 범위와 제한 사항을 함께 확인하세요." : "AI 분석 성공으로 간주하지 않습니다.",
  };
  const macroStatus = agents[0].state;
  const macroFlows = macroStatus === "success" || macroStatus === "partial" ? Array.from(briefing.macro_analysis.matchAll(/시장 흐름:\s*([^\n]+)/g), x => x[1].trim()).filter(Boolean).slice(0,2) : [];
  const marker = "[Macro Agent 종합]";
  const index = briefing.macro_analysis.indexOf(marker);
  const macroOverview = (macroStatus === "success" || macroStatus === "partial") && index >= 0 ? briefing.macro_analysis.slice(index + marker.length).split("\n").map(x => x.trim()).find(Boolean) : undefined;
  return { agents, successCount, knownCount, overall, summary, macroFlows,
    macroOverview: macroOverview || (macroStatus === "fallback" || macroStatus === "error" ? "Macro 분석이 완료되지 않았습니다. 원본 뉴스와 상세 리포트를 확인하세요." : "상세 리포트에서 저장된 분석 내용을 확인하세요."),
    macroHeadline: macroFlows[0] || (macroStatus === "fallback" || macroStatus === "error" ? "시장 분석 제한" : "확인된 핵심 흐름 없음"),
  };
}

const groupMeta = [
  { title: "강세", tone: "positive" }, { title: "긍정 관찰", tone: "primary" },
  { title: "중립", tone: "neutral" }, { title: "주의 관찰", tone: "warning" }, { title: "약세", tone: "negative" },
] as const;
export function sectorGroups(briefing: BriefingResponse) {
  const state = buildOverview(briefing).agents[1].state;
  if (state !== "success" && state !== "partial") return null;
  const data = asRecord(briefing.metadata.sector_data);
  const groups = asRecord(data?.groups);
  const distribution = asRecord(data?.distribution);
  if (!groups || !distribution) return null;
  const seen = new Set<string>();
  const result: { title: string; tone: Tone; stocks: string[] }[] = [];
  for (const meta of groupMeta) {
    const rows = groups[meta.title];
    if (!Array.isArray(rows) || distribution[meta.title] !== rows.length) return null;
    const stocks: string[] = [];
    for (const value of rows) {
      const row = asRecord(value);
      if (!row || !ticker(row.ticker) || !nonempty(row.name) || seen.has(row.ticker)) return null;
      const market = briefing.market_data.find(x => x.ticker === row.ticker);
      if (!market || market.name.trim() !== row.name || market.current_price !== row.current_price || !finite(row.momentum_score)) return null;
      seen.add(row.ticker); stocks.push(row.name);
    }
    result.push({ ...meta, stocks });
  }
  const validation = asRecord(data?.validation);
  if (!validation || validation.valid_count !== seen.size || validation.input_count !== briefing.market_data.length || validation.rejected_count !== briefing.market_data.length - seen.size || (state === "success" && seen.size !== briefing.market_data.length)) return null;
  return result;
}
export function interestStocks(briefing: BriefingResponse) {
  const state = buildOverview(briefing).agents[2].state;
  if (state !== "success" && state !== "partial") return null;
  const data = asRecord(briefing.metadata.interest_data);
  const top = data?.top_candidates;
  if (!Array.isArray(top) || top.length > 5) return null;
  const seen = new Set<string>();
  const result = [];
  for (const [index, value] of top.entries()) {
    const row = asRecord(value);
    if (!row || !ticker(row.ticker) || !nonempty(row.name) || seen.has(row.ticker) || !finite(row.interest_score) || row.interest_score < 0 || !finite(row.news_count) || !Number.isSafeInteger(row.news_count) || row.news_count < 0) return null;
    if (row.current_price !== null && (!finite(row.current_price) || row.current_price <= 0)) return null;
    if (row.change_rate !== null && !finite(row.change_rate)) return null;
    if ((row.change_rate === null) !== (row.current_price === null)) return null;
    if (row.change_rate === null ? row.price_status !== "unavailable" : row.price_status !== "success") return null;
    if (!Array.isArray(row.news_evidence) || row.news_evidence.length !== row.news_count || !row.news_evidence.every(nonempty)) return null;
    seen.add(row.ticker);
    const change = row.change_rate;
    result.push({ rank: String(index + 1).padStart(2,"0"), name: row.name, ticker: row.ticker,
      currentPrice: row.current_price === null ? "미확인" : `${row.current_price.toLocaleString("ko-KR")}원`,
      change, changeLabel: change === null ? "미확인" : `${change > 0 ? "+" : ""}${change.toFixed(2)}%`,
      type: row.news_count > 0 ? "뉴스 기반 관심" : "단순 급등", score: row.interest_score,
      newsCount: row.news_count, newsEvidence: row.news_evidence as string[],
      priceDate: nonempty(row.price_date) ? row.price_date : null,
    });
  }
  return result;
}
