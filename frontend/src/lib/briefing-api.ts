import { adaptBriefing, adaptHistory } from "./briefing-adapter";

export class BriefingApiError extends Error {
  constructor(message: string, public readonly status?: number) {
    super(message); this.name = "BriefingApiError";
  }
}

function baseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim() || "http://127.0.0.1:8000";
  return configured.replace(/\/+$/, "") + "/api/briefings";
}

async function request(path: string, method: "GET" | "POST", timeoutMs: number, signal?: AbortSignal, body?: { recipient_email: string }): Promise<unknown> {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  if (signal?.aborted) cancel();
  signal?.addEventListener("abort", cancel, { once: true });
  const timer = setTimeout(cancel, timeoutMs);
  try {
    const response = await fetch(baseUrl() + path, {
      method, headers: { Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}), cache: "no-store", signal: controller.signal,
    });
    if (!response.ok) throw new BriefingApiError("브리핑 요청에 실패했습니다.", response.status);
    return await response.json();
  } catch (error) {
    if (signal?.aborted) throw new DOMException("요청 취소", "AbortError");
    if (controller.signal.aborted) throw new BriefingApiError("브리핑 요청 시간이 초과되었습니다.");
    if (error instanceof BriefingApiError) throw error;
    throw new BriefingApiError("브리핑 서버 또는 응답을 확인해 주세요.");
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", cancel);
  }
}

export async function getLatestBriefing(signal?: AbortSignal) {
  try { return adaptBriefing(await request("/latest", "GET", 15000, signal)); }
  catch (error) { if (error instanceof BriefingApiError && error.status === 404) return null; throw error; }
}
export async function getBriefing(id: number, signal?: AbortSignal) {
  if (!Number.isSafeInteger(id) || id <= 0) throw new BriefingApiError("잘못된 브리핑 ID입니다.");
  return adaptBriefing(await request(`/${id}`, "GET", 15000, signal));
}
export async function getBriefingHistory(limit = 20, signal?: AbortSignal) {
  if (!Number.isInteger(limit) || limit < 1 || limit > 100) throw new BriefingApiError("조회 범위는 1~100개입니다.");
  return adaptHistory(await request(`?limit=${limit}`, "GET", 15000, signal));
}
export function isValidRecipientEmail(value: string): boolean {
  if (value.length > 254 || /[^\x21-\x7e]/.test(value)) return false;
  const parts = value.split("@");
  if (parts.length !== 2) return false;
  const [local, domain] = parts;
  const labels = domain.split(".");
  return local.length <= 64 && /^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$/.test(local)
    && labels.length >= 2 && labels.every(label => /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(label));
}

export async function createBriefing(signal?: AbortSignal, recipientEmail?: string) {
  if (recipientEmail !== undefined && !isValidRecipientEmail(recipientEmail)) throw new BriefingApiError("수신 이메일 형식이 올바르지 않습니다.");
  const raw = await request("/run", "POST", 300000, signal,
    recipientEmail === undefined ? undefined : { recipient_email: recipientEmail });
  const data = adaptBriefing(raw);
  const delivery = (raw as Record<string, unknown>).email_delivery;
  const emailDelivery: "not_requested" | "submitted" | "unconfirmed" = recipientEmail === undefined
    ? "not_requested" : delivery === "submitted" ? "submitted" : "unconfirmed";
  return { ...data, emailDelivery };
}
