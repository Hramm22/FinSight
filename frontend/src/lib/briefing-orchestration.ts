import type { BriefingResponse } from "../types/briefing";
import { asRecord } from "./briefing-view";

const agents = ["macro", "sector", "interest"] as const;
const routeAgents = [...agents, "summary"];
const sources = ["system", "llm", "fallback"];
const safeReasons = ["완료", "필수 Agent 순차 실행", "재실행 가능한 Agent 없음 (실행 한도 또는 재시도 제외 상태)", "Agent 실행 경로 기록"];
function count(value: unknown): number | null {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null;
}
function date(value: unknown): string | null {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = new Date(value + "T00:00:00Z");
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value ? value : null;
}
export function buildOrchestration(briefing: BriefingResponse) {
  const m = briefing.metadata;
  const attempts = asRecord(m.agent_attempts);
  const agentAttempts = agents.map(agent => ({ agent, count: count(attempts?.[agent]) }));
  const raw = m.routing_log;
  const routes = Array.isArray(raw) ? raw.map(item => {
    const row = asRecord(item);
    const agent = row?.agent;
    const source = row?.source;
    const attempt = count(row?.attempt);
    if (typeof agent !== "string" || !routeAgents.includes(agent as typeof routeAgents[number]) || typeof source !== "string" || !sources.includes(source) || attempt === null || (agent === "summary" ? attempt !== 0 : attempt < 1)) return null;
    return { agent, source, attempt: agent === "summary" ? null : attempt,
      reason: typeof row?.reason === "string" && safeReasons.includes(row.reason) ? row.reason : "Agent 실행 경로 기록" };
  }) : null;
  const validRoutes = routes && routes.every(row => row !== null) ? routes : null;
  const cross = asRecord(m.cross_collection);
  const issues = Array.isArray(cross?.issues) && cross.issues.every(x => typeof x === "string" && x.trim()) ? cross.issues as string[] : null;
  const marketDate = date(cross?.market_price_date);
  const interestDate = date(cross?.interest_price_date);
  const crossState = cross?.status === "error" ? "error" : cross?.status === "success" && issues?.length === 0 && marketDate !== null && marketDate === interestDate ? "success" : "unknown";
  // Only expose public, known diagnostic messages; never render arbitrary internal errors.
  const publicIssues = issues?.map(issue => ["필수 Agent 상태 검증 실패", "Market·Interest 거래일 불일치", "뉴스 수집 불완전", "시장 수집 불완전", "관심 종목 수집 불완전"].includes(issue) ? issue : "세부 검증 사항은 서버 로그를 확인해 주세요.") ?? null;
  return { agentAttempts, routes: validRoutes, crossState, marketDate, interestDate, issues: publicIssues };
}
