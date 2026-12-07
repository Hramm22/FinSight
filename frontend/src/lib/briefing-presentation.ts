import type { BriefingHistoryItem } from "../types/briefing";

// Offset 없는 기존 DB 시간은 한국 서버의 현지 시각으로 해석합니다.
export function briefingDate(value: string): Date {
  const naive = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/;
  return new Date(naive.test(value) ? `${value}+09:00` : value);
}

export function isCurrentBriefing(item: BriefingHistoryItem | null, latestId: number | null, now = new Date()): boolean {
  if (!item || latestId !== item.id) return false;
  const date = briefingDate(item.created_at);
  if (!Number.isFinite(date.getTime()) || !Number.isFinite(now.getTime())) return false;
  const formatter = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit" });
  return formatter.format(date) === formatter.format(now);
}
