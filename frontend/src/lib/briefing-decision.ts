import type { BriefingResponse } from "../types/briefing";
import { asRecord } from "./briefing-view";
import { buildOrchestration } from "./briefing-orchestration";

const actions = ["HOLD", "RESEARCH", "PROPOSE_TRADE", "NO_ACTION"] as const;
type Action = typeof actions[number];
function text(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}
function ticker(value: unknown): value is string {
  return typeof value === "string" && value.length === 6 && /^[0-9]{4}[0-9A-HJ-NP-TV-Z][0-9]$/.test(value);
}
function count(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}
function evidence(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(text);
}

export function buildDecision(briefing: BriefingResponse) {
  const m = briefing.metadata;
  const d = asRecord(m.decision);
  const action = typeof d?.action === "string" && actions.includes(d.action as Action) ? d.action as Action : null;
  const valid = action !== null && text(d?.reason) && evidence(d?.evidence) &&
    (action === "PROPOSE_TRADE" ? ticker(d?.ticker) && (d?.side === "BUY" || d?.side === "SELL") && d.evidence.length === 1 : d?.ticker === "" && d?.side === "" && d.evidence.length === 0);
  const decision = valid ? { action: action!, reason: d!.reason as string, ticker: d!.ticker as string, side: d!.side as string, evidence: [...d!.evidence as string[]] } : null;
  const p = asRecord(m.trade_proposal);
  const r = asRecord(m.research_result);
  const research = decision?.action === "RESEARCH" && r?.status === "reviewed" && count(r.news_count) && count(r.market_count) && count(r.interest_count)
    ? { news: r.news_count, market: r.market_count, interest: r.interest_count } : null;
  const cross = buildOrchestration(briefing).crossState;
  const matches = decision?.action === "PROPOSE_TRADE" && p?.ticker === decision.ticker && p?.side === decision.side && p?.reason === decision.reason && evidence(p?.evidence) && p.evidence.length === 1 && p.evidence[0] === decision.evidence[0];
  const pending = matches && p?.status === "awaiting_approval" && p.quantity === null && p.executed === false && cross === "success";
  const rejected = decision?.action === "PROPOSE_TRADE" && p?.status === "rejected" && text(p.reason);
  const proposalState = pending ? "awaiting_approval" : rejected ? "rejected" : decision && decision.action !== "PROPOSE_TRADE" && (m.trade_proposal === null || m.trade_proposal === undefined) ? "none" : "unknown";
  return { decision, research, proposalState, proposal: pending && decision ? { ticker: decision.ticker, side: decision.side, evidence: [...decision.evidence] } : null,
    rejectionReason: rejected ? p!.reason as string : null };
}
