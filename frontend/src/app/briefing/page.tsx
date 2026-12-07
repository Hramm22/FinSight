"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { briefingDate, isCurrentBriefing } from "../../lib/briefing-presentation";
import { buildDecision } from "../../lib/briefing-decision";
import { buildOrchestration } from "../../lib/briefing-orchestration";
import { getLatestBriefing, getBriefing, getBriefingHistory, createBriefing, isValidRecipientEmail } from "../../lib/briefing-api";
import { BriefingOperationGate, GENERATION_UNCERTAIN, type BriefingOperation } from "../../lib/briefing-operation";
import type { BriefingResponse, BriefingHistoryItem } from "../../types/briefing";
import { buildOverview, sectorGroups, interestStocks as getInterestStocks } from "../../lib/briefing-view";
import type { Dispatch, RefObject, SetStateAction } from "react";

const NEWS_BATCH_SIZE = 5;

const agentSteps = [
  {
    number: "01",
    name: "Macro Agent",
    description: "뉴스에서 시장 흐름과 주요 이슈를 추출합니다.",
  },
  {
    number: "02",
    name: "Sector Agent",
    description: "수익률과 모멘텀 점수를 기준으로 종목을 분류합니다.",
  },
  {
    number: "03",
    name: "Interest Agent",
    description: "뉴스 언급과 가격 변동을 바탕으로 관심 종목을 선별합니다.",
  },
  {
    number: "04",
    name: "Summary Agent",
    description: "각 Agent 결과를 하나의 시장 브리핑으로 통합합니다.",
  },
];

function toneClasses(tone: string) {
  if (tone === "neutral") {
    return { text: "text-[var(--neutral)]", dot: "bg-[var(--neutral)]", background: "bg-[var(--neutral-soft)]", border: "border-[#d5dce5]" };
  }
  if (tone === "positive") {
    return {
      text: "text-[var(--positive)]",
      dot: "bg-[var(--positive)]",
      background: "bg-[var(--positive-soft)]",
      border: "border-[#cce4da]",
    };
  }

  if (tone === "negative") {
    return {
      text: "text-[var(--negative)]",
      dot: "bg-[var(--negative)]",
      background: "bg-[var(--negative-soft)]",
      border: "border-[#eccbd0]",
    };
  }

  if (tone === "warning") {
    return {
      text: "text-[var(--warning)]",
      dot: "bg-[var(--warning)]",
      background: "bg-[var(--warning-soft)]",
      border: "border-[#e7dcae]",
    };
  }

  return {
    text: "text-[var(--primary)]",
    dot: "bg-[var(--primary)]",
    background: "bg-[var(--primary-soft)]",
    border: "border-[#cad8e2]",
  };
}

function SectionHeading({
  label,
  title,
  description,
}: {
  label: string;
  title: string;
  description?: string;
}) {
  return (
    <div className="flex flex-col justify-between gap-5 lg:flex-row lg:items-end">
      <div>
        <p className="text-[11px] font-semibold tracking-[0.16em] text-[var(--primary)] uppercase">
          {label}
        </p>

        <h2 className="mt-3 break-keep text-[28px] font-semibold tracking-[-0.045em] sm:text-[34px] md:text-[44px]">
          {title}
        </h2>
      </div>

      {description && (
        <p className="max-w-md break-keep text-[14px] leading-7 text-[var(--muted)]">
          {description}
        </p>
      )}
    </div>
  );
}

export default function BriefingPage() {
  const [briefing, setBriefing] = useState<BriefingResponse | null>(null);
  const [operation, setOperation] = useState<BriefingOperation | null>(null);
  const [history, setHistory] = useState<BriefingHistoryItem[] | null>(null);
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [emailOpen, setEmailOpen] = useState(false);
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [recipientEmail, setRecipientEmail] = useState("");
  const [generationUncertain, setGenerationUncertain] = useState(false);
  const [latestId, setLatestId] = useState<number | null>(null);
  const historical = briefing !== null && !isCurrentBriefing(briefing, latestId);
  const gate = useRef(new BriefingOperationGate());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [visibleNewsCount, setVisibleNewsCount] = useState(NEWS_BATCH_SIZE);
  const [isSummaryExpanded, setIsSummaryExpanded] = useState(false);
  const [isMacroExpanded, setIsMacroExpanded] = useState(false);
  const [isSectorExpanded, setIsSectorExpanded] = useState(false);
  const [isInterestExpanded, setIsInterestExpanded] = useState(false);

  const summaryRef = useRef<HTMLDivElement>(null);
  const macroRef = useRef<HTMLElement>(null);
  const sectorRef = useRef<HTMLElement>(null);
  const interestRef = useRef<HTMLDivElement>(null);
  const newsSectionRef = useRef<HTMLElement>(null);
  const newsItemRefs = useRef<Record<number, HTMLAnchorElement | null>>({});

  const summaryDetailRef = useRef<HTMLDivElement>(null);
  const macroDetailRef = useRef<HTMLDivElement>(null);
  const sectorDetailRef = useRef<HTMLDivElement>(null);
  const interestDetailRef = useRef<HTMLDivElement>(null);

  function toggleReport(
    isExpanded: boolean,
    setExpanded: Dispatch<SetStateAction<boolean>>,
    sectionRef: RefObject<HTMLElement | HTMLDivElement | null>,
    detailRef: RefObject<HTMLDivElement | null>,
  ) {
    if (isExpanded) {
      setExpanded(false);

      window.setTimeout(() => {
        sectionRef.current?.scrollIntoView({
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
          block: "start",
        });
      }, 120);

      return;
    }

    setExpanded(true);

    window.setTimeout(() => {
      detailRef.current?.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
        block: "start",
      });
    }, 120);
  }

  useEffect(() => {
    const controller = new AbortController();
    const operationGate = gate.current;

    async function fetchBriefing() {
      try {
        setLoading(true);
        setError("");

        const data = await getLatestBriefing(controller.signal);
        if (controller.signal.aborted) return;

        setBriefing(data);
        setLatestId(data?.id ?? null);
        setVisibleNewsCount(NEWS_BATCH_SIZE);
        setIsSummaryExpanded(false);
        setIsMacroExpanded(false);
        setIsSectorExpanded(false);
        setIsInterestExpanded(false);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }

        if (!controller.signal.aborted) setError("브리핑을 불러오지 못했습니다.");
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    fetchBriefing();

    return () => {
      controller.abort();
      operationGate.cancel();
    };
  }, []);

  async function runOperation(kind: BriefingOperation, id?: number, recipient?: string) {
    const controller = gate.current.begin(kind);
    if (!controller) return;
    setOperation(kind);
    setNotice("");
    let uncertain = false;
    try {
      if (kind === "history") {
        const entries = await getBriefingHistory(100, controller.signal);
        if (!controller.signal.aborted) {
          setHistory(entries);
          setLatestId(entries.length ? Math.max(...entries.map(item => item.id)) : null);
        }
        return;
      }
      const created = kind === "create" ? await createBriefing(controller.signal, recipient) : null;
      const data = created ?? (kind === "detail" && id !== undefined ? await getBriefing(id, controller.signal)
        : await getLatestBriefing(controller.signal));
      if (controller.signal.aborted) return;
      if (kind === "detail" && data?.id !== id) throw new Error("브리핑 ID 불일치");
      setBriefing(data);
      setError("");
      if (kind !== "detail") setLatestId(data?.id ?? null);
      setVisibleNewsCount(NEWS_BATCH_SIZE);
      setIsSummaryExpanded(false);
      setIsMacroExpanded(false);
      setIsSectorExpanded(false);
      setIsInterestExpanded(false);
      setArchiveOpen(false);
      if (kind === "create") {
        setHistory(null);
        setNotice("새 브리핑이 저장되었습니다. " + (created?.emailDelivery === "submitted"
          ? "메일 서버가 발송 요청을 수락했습니다. 실제 수신 여부는 메일함에서 확인하세요."
          : created?.emailDelivery === "unconfirmed" ? "이메일 발송 결과를 확인하지 못했습니다. 브리핑은 정상 저장되었습니다. 자동 재발송은 하지 않습니다."
          : "이메일 발송은 요청하지 않았습니다."));
      }
    } catch {
      if (controller.signal.aborted) return;
      if (kind === "create") {
        uncertain = true;
        setGenerationUncertain(true);
        setHistory(null);
        setNotice(GENERATION_UNCERTAIN);
      } else {
        setNotice("조회하지 못했습니다. 기존 화면을 유지합니다. 다시 조회해 주세요.");
      }
    } finally {
      gate.current.finish(controller, uncertain);
      if (!controller.signal.aborted) setOperation(null);
    }
  }

  function confirmCreation() {
    const recipient = emailEnabled ? recipientEmail.trim() : undefined;
    if (recipient !== undefined && !isValidRecipientEmail(recipient)) {
      setEmailOpen(true);
      setNotice("올바른 수신 이메일 주소를 입력해 주세요.");
      return;
    }
    const message = recipient === undefined ? "새 시장 브리핑을 생성하시겠습니까? 이메일은 발송하지 않습니다."
      : `새 시장 브리핑을 생성하고 ${recipient} 주소로 발송하시겠습니까? 본인 또는 수신에 동의한 주소만 사용하세요.`;
    if (window.confirm(message)) void runOperation("create", undefined, recipient);
  }

  const controls = (
    <div className="border-b border-[#d7dee7] py-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <p className="fin-label">{historical ? "ARCHIVED BRIEFING" : "BRIEFING WORKSPACE"}</p>
        <div className="flex flex-wrap items-center gap-5 text-sm font-semibold">
          <button type="button" disabled={operation !== null} onClick={() => void runOperation("latest")} className="bg-transparent py-2 hover:underline disabled:opacity-40">최신 브리핑 ↗</button>
          <button type="button" disabled={operation !== null} aria-expanded={archiveOpen} onClick={() => { setArchiveOpen(!archiveOpen); if (!archiveOpen) void runOperation("history"); }} className="bg-transparent py-2 hover:underline disabled:opacity-40">브리핑 이력 {archiveOpen ? "↑" : "↓"}</button>
          <button type="button" disabled={operation !== null} aria-expanded={emailOpen} aria-controls="email-delivery-settings" onClick={() => setEmailOpen(!emailOpen)} className="bg-transparent py-2 hover:underline disabled:opacity-40">이메일 설정 {emailEnabled ? "· ON" : "· OFF"} {emailOpen ? "↑" : "↓"}</button>
          <button type="button" disabled={operation !== null || generationUncertain} onClick={confirmCreation} className="rounded-lg bg-[var(--primary)] px-4 py-2.5 text-white disabled:opacity-40">{operation === "create" ? <span className="inline-flex items-center gap-2"><span aria-hidden="true" className="h-4 w-4 rounded-full border-2 border-current border-r-transparent motion-safe:animate-spin" />생성 중</span> : "새 브리핑 생성 +"}</button>
        </div>
      </div>
      <div role="status" aria-live="polite" className="text-sm leading-7 text-[var(--muted)]">
        {operation === "create" ? "브리핑 생성 요청 중입니다. 기존 리포트는 유지되며 완료될 때까지 다른 요청은 제한됩니다." : operation ? "브리핑을 조회하는 중입니다." : notice}
      </div>
      {generationUncertain && notice !== GENERATION_UNCERTAIN && <p className="mt-2 text-sm leading-7 text-[var(--warning)]">{GENERATION_UNCERTAIN}</p>}
      {emailOpen && <section id="email-delivery-settings" className="mt-5 rounded-[16px] border border-[#cbd3dd] bg-white p-4 sm:p-6" aria-label="이메일 수신 설정">
        <p className="fin-label">EMAIL DELIVERY</p>
        <h2 className="mt-3 text-2xl font-semibold tracking-tight">시장의 흐름을, 당신의 메일함으로.</h2>
        <p className="mt-2 break-keep text-sm leading-7 text-[var(--muted)]">새 브리핑을 생성할 때 지정한 이메일로 전달합니다. 본인 또는 수신에 동의한 주소만 입력하세요.</p>
        <label className="mt-5 flex items-center gap-3 text-sm font-medium"><input type="checkbox" checked={emailEnabled} disabled={operation !== null} onChange={event => setEmailEnabled(event.target.checked)} className="h-4 w-4 accent-[var(--primary)]" />이메일로 브리핑 받기</label>
        {emailEnabled && <div className="mt-4 max-w-xl"><label htmlFor="briefing-recipient" className="block text-sm font-medium">수신 이메일</label><input id="briefing-recipient" type="email" autoComplete="email" maxLength={254} value={recipientEmail} disabled={operation !== null} onChange={event => setRecipientEmail(event.target.value)} placeholder="example@gmail.com" aria-invalid={recipientEmail.length > 0 && !isValidRecipientEmail(recipientEmail.trim())} aria-describedby="recipient-hint" className="mt-2 w-full min-w-0 rounded-lg border border-[#cbd3dd] bg-white px-3 py-3 text-sm focus-visible:outline-2 focus-visible:outline-[var(--primary)]" /><p id="recipient-hint" className="mt-2 break-keep text-xs leading-6 text-[var(--muted)]">{isValidRecipientEmail(recipientEmail.trim()) ? "입력 형식 정상 · 이메일 주소는 브리핑 DB에 저장되지 않습니다." : "올바른 이메일 주소를 입력하세요."}</p></div>}
        {!emailEnabled && <p className="mt-3 text-xs text-[var(--muted)]">브리핑은 웹에서만 제공됩니다.</p>}
      </section>}
      {archiveOpen && <section className="mt-5 rounded-[16px] border border-[#cbd3dd] bg-white p-6" aria-label="브리핑 이력">
        <p className="fin-label">BRIEFING ARCHIVE</p>
        <h2 className="mt-3 text-2xl font-semibold">시장의 흐름을 기록하다.</h2>
        <p className="mt-2 text-xs text-[var(--muted)]">최근 저장 기록 최대 100개</p>
        {history === null ? <p className="mt-4 text-sm">{operation === "history" ? "이력을 불러오는 중입니다." : "이력을 확인하지 못했습니다."}</p> : history.length === 0 ? <p className="mt-4 text-sm">저장된 브리핑이 없습니다.</p> : <ul className="mt-4 max-h-[420px] overflow-y-auto pr-3 [scrollbar-width:thin] [scrollbar-color:#aebbc7_#f4f6f8] divide-y divide-[#d7dee7]">
          {history.map((item) => <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-4"><div><p className="font-semibold">Briefing #{item.id}{briefing?.id === item.id ? " · 현재 표시" : ""}</p><p className="mt-1 text-xs text-[var(--muted)]">{briefingDate(item.created_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })}</p></div><button type="button" disabled={operation !== null} onClick={() => void runOperation("detail", item.id)} className="bg-transparent text-sm font-semibold hover:underline disabled:opacity-40">리포트 보기 →</button></li>)}
        </ul>}
        <button type="button" disabled={operation !== null} onClick={() => void runOperation("history")} className="mt-4 bg-transparent text-sm hover:underline disabled:opacity-40">이력 새로고침 ↻</button>
      </section>}
    </div>
  );

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-white text-[var(--foreground)]">
        <div className="text-center">
          <span className="mx-auto block h-8 w-8 animate-spin rounded-full border-2 border-[#d5dce5] border-t-[var(--primary)]" />

          <p className="mt-5 text-[14px] font-medium text-[var(--muted)]">
            최신 브리핑을 불러오는 중입니다.
          </p>
        </div>
      </main>
    );
  }

  if (error) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-white px-6 text-[var(--foreground)]">
        <div className="max-w-md text-center">
          <p className="text-[22px] font-semibold tracking-[-0.035em]">
            브리핑을 불러오지 못했습니다.
          </p>

          <p className="mt-4 break-keep text-[14px] leading-7 text-[var(--muted)]">
            FastAPI 서버가 실행 중인지 확인한 뒤 페이지를 새로고침해 주세요.
          </p>

          <p className="mt-2 text-[12px] text-[var(--negative)]">{error}</p>

          <button
            type="button"
            onClick={() => window.location.reload()}
            className="mt-7 rounded-[9px] bg-[var(--foreground)] px-5 py-3 text-[13px] font-semibold text-white transition-opacity hover:opacity-85"
          >
            다시 시도
          </button>
        </div>
      </main>
    );
  }

  if (!briefing) {
    return (
      <main className="min-h-screen bg-white text-[var(--foreground)]">
        <div className="fin-container pt-12"><Link href="/" className="text-2xl font-semibold">FinSight</Link>{controls}<p className="py-16 text-center text-sm text-[var(--muted)]">표시할 브리핑 데이터가 없습니다. 새 브리핑을 생성할 수 있습니다.</p></div>
      </main>
    );
  }

  const createdAt = briefingDate(briefing.created_at);

  const formattedDate = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul",
    year: "numeric",
    month: "long",
    day: "numeric",
  }).format(createdAt);

  const formattedTime = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(createdAt);

  const visibleNews = briefing.news_data.slice(0, visibleNewsCount);
  const hasMoreNews = visibleNewsCount < briefing.news_data.length;
  const isNewsExpanded =
    briefing.news_data.length > NEWS_BATCH_SIZE && !hasMoreNews;
  const view = buildOverview(briefing);
  const orchestration = buildOrchestration(briefing);
  const decisionView = buildDecision(briefing);
  const { macroFlows, macroOverview } = view;
  const sectorDistribution = sectorGroups(briefing);
  const interestStocks = getInterestStocks(briefing);
  const overallTone = toneClasses(view.overall.tone);
  const summarySignals = [
    { label: "Macro", value: view.agents[0].label, tone: view.agents[0].tone, description: view.macroHeadline },
    { label: "Sector", value: view.agents[1].label, tone: view.agents[1].tone, description: sectorDistribution === null ? "구조화 분류 정보 없음" : sectorDistribution.map(g => `${g.title} ${g.stocks.length}개`).join(" · ") },
    { label: "Interest", value: view.agents[2].label, tone: view.agents[2].tone, description: interestStocks === null ? "구조화 관심 종목 정보 없음" : `표시 가능한 관심 종목 ${interestStocks.length}개` },
  ];

  const totalNewsCount = briefing.news_data.length;

  function handleNewsToggle() {
    if (hasMoreNews) {
      const firstNewItemIndex = visibleNewsCount;

      setVisibleNewsCount((currentCount) =>
        Math.min(currentCount + NEWS_BATCH_SIZE, totalNewsCount),
      );

      window.setTimeout(() => {
        newsItemRefs.current[firstNewItemIndex]?.scrollIntoView({
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
          block: "start",
        });
      }, 120);

      return;
    }

    setVisibleNewsCount(NEWS_BATCH_SIZE);

    window.setTimeout(() => {
      newsSectionRef.current?.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
        block: "start",
      });
    }, 120);
  }

  return (
    <main className="min-h-screen bg-white text-[var(--foreground)]">
      <header className="sticky top-0 z-50 border-b border-[#d1d8e1] bg-white/95 shadow-[0_1px_12px_rgba(15,23,42,0.035)] backdrop-blur-xl">
        <div className="fin-container flex h-[76px] items-center justify-between">
          <Link
            href="/?opening=1"
            className="text-[25px] font-semibold tracking-[-0.055em]"
            aria-label="FinSight 오프닝과 랜딩 페이지로 이동"
          >
            FinSight
          </Link>

          <nav className="hidden items-center gap-9 text-[14px] font-medium text-[var(--muted)] md:flex">
            <a
              href="#overview"
              className="text-[var(--foreground)] transition-colors hover:text-[var(--primary)]"
            >
              Overview
            </a>

            <a
              href="#market"
              className="transition-colors hover:text-[var(--foreground)]"
            >
              Market
            </a>

            <a
              href="#focus"
              className="transition-colors hover:text-[var(--foreground)]"
            >
              Focus
            </a>

            <a
              href="#news"
              className="transition-colors hover:text-[var(--foreground)]"
            >
              News
            </a>
          </nav>

          <div className="flex items-center gap-5">
            <span className={`hidden items-center gap-2 text-[11px] font-semibold sm:flex ${overallTone.text}`}>
              <span className={`h-2 w-2 rounded-full ${overallTone.dot}`} />
              {view.overall.label}
            </span>

            <a
              href="#summary"
              className="group relative inline-flex items-center gap-2 py-2 text-[13px] font-semibold text-[var(--foreground)] transition-colors hover:text-[var(--primary)]"
            >
              AI Briefing

              <span
                aria-hidden="true"
                className="text-[13px] transition-transform duration-200 group-hover:translate-y-0.5"
              >
                ↓
              </span>

              <span className="absolute right-0 bottom-0 left-0 h-px origin-left scale-x-0 bg-[var(--foreground)] transition-transform duration-200 group-hover:scale-x-100" />
            </a>
          </div>
        </div>
      </header>

      <div className="fin-container">{controls}</div>

      <section
        id="overview"
        className="fin-container pt-14 pb-12 md:pt-20 md:pb-16"
      >
        <div className="grid gap-12 border-b border-[#c9d1db] pb-14 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)] lg:items-end">
          <div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[12px] font-medium text-[var(--muted)]">
              <span>{formattedDate}</span>

              <span className="hidden h-3 w-px bg-[#c9d1db] sm:block" />

              <span>Briefing #{briefing.id}</span>

              <span className="hidden h-3 w-px bg-[#c9d1db] sm:block" />

              <span className="text-[var(--positive)]">
                {formattedTime} Update
              </span>
            </div>

            <h1 className="mt-7 max-w-4xl text-[clamp(3rem,6vw,6.2rem)] leading-[0.98] font-semibold tracking-[-0.07em]">
              {historical ? "그날의 시장을" : "오늘 시장을"}
              <br />
              한 번에 읽는
              <br />
              브리핑.
            </h1>

            <p className="mt-8 max-w-2xl break-keep text-[16px] leading-8 text-[var(--muted)]">
              뉴스와 시장 데이터를 분석해 수집 시점의 흐름, 종목 분류,
              관심 종목과 근거를 하나의 순서로 정리했습니다.
            </p>
          </div>

          <aside className="rounded-[16px] border border-[#cbd3dd] bg-[#f7f9fb] p-6 shadow-[0_10px_32px_rgba(15,23,42,0.05)] sm:p-8">
            <div className="flex items-center justify-between border-b border-[#d5dce5] pb-5">
              <div>
                <p className="text-[11px] font-semibold tracking-[0.13em] text-[var(--muted)] uppercase">
                  {historical ? "Archived Brief" : "Current Brief"}
                </p>

                <p className="mt-2 text-[17px] font-semibold">
                  {view.overall.title}
                </p>
              </div>

              <span className={`rounded-full border px-3 py-1.5 text-[10px] font-semibold ${overallTone.border} ${overallTone.background} ${overallTone.text}`}>
                {view.overall.label}
              </span>
            </div>

            <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-[10px] bg-[#d8dee6] sm:grid-cols-4 lg:grid-cols-2">
              {[
                ["News", String(briefing.news_data.length).padStart(2, "0")],
                ["Stocks", String(briefing.market_data.length).padStart(2, "0")],
                ["분석 성공", view.knownCount ? `${view.successCount}/4` : "—"],
                ["Focus", interestStocks === null ? "—" : String(interestStocks.length).padStart(2, "0")],
              ].map(([label, value]) => (
                <div key={label} className="bg-white p-5">
                  <dt className="text-[10px] font-semibold tracking-[0.12em] text-[var(--muted)] uppercase">
                    {label}
                  </dt>

                  <dd className="fin-tabular mt-3 text-[31px] font-semibold tracking-[-0.04em]">
                    {value}
                  </dd>
                </div>
              ))}
            </dl>
          </aside>
        </div>
      </section>

      <section
        id="summary"
        className="border-y border-[#c8d0da] bg-[#f7f9fb]"
      >
        <div ref={summaryRef} className="fin-container scroll-mt-24 py-16 md:py-24">
          <SectionHeading
            label="Summary Agent"
            title={historical ? "저장된 AI 브리핑" : "오늘의 AI 브리핑"}
            description="각 Agent의 분석 결과를 바탕으로 해당 브리핑의 주요 내용을 정리했습니다."
          />

          <div className="mt-12 overflow-hidden rounded-[18px] border border-[#cbd3dd] bg-white shadow-[0_12px_38px_rgba(15,23,42,0.055)]">
            <div className="grid lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
              <article className="px-7 py-10 sm:px-9 lg:border-r lg:border-[#d1d8e1] lg:px-10 lg:py-12">
                <p className="text-[11px] font-semibold tracking-[0.12em] text-[var(--muted)] uppercase">
                  Briefing Overview
                </p>

                <h3 className="mt-5 max-w-xl text-[30px] leading-[1.3] font-semibold tracking-[-0.04em] sm:text-[38px]">
                  {view.summary.title}
                </h3>

                <p className="mt-6 max-w-xl break-keep text-[15px] leading-8 text-[var(--muted)]">
                  {view.summary.body}
                </p>

                <div className="mt-9 border-t border-[#d6dde6] pt-6">
                  <p className="text-[11px] font-semibold tracking-[0.12em] text-[var(--primary)] uppercase">
                    Report Note
                  </p>

                  <p className="mt-3 max-w-xl break-keep text-[13px] leading-7 text-[var(--muted)]">
                    {view.summary.note}
                  </p>
                </div>
              </article>

              <div className="divide-y divide-[#d7dee7] px-7 sm:px-9 lg:px-10">
                {summarySignals.map((signal, index) => (
                  <article
                    key={signal.label}
                    className="grid gap-5 py-8 sm:grid-cols-[32px_minmax(100px,0.8fr)_minmax(0,1fr)] sm:items-center"
                  >
                    <span className="fin-tabular text-[12px] font-semibold text-[var(--primary)]">
                      {String(index + 1).padStart(2, "0")}
                    </span>

                    <div>
                      <p className="text-[11px] font-semibold tracking-[0.1em] text-[var(--muted)] uppercase">
                        {signal.label}
                      </p>

                      <h3 className={`mt-2 flex items-center gap-2 text-[19px] font-semibold tracking-[-0.025em] ${toneClasses(signal.tone).text}`}>
                        <span aria-hidden="true" className={`h-2 w-2 rounded-full ${toneClasses(signal.tone).dot}`} />
                        {signal.value}
                      </h3>
                    </div>

                    <p className="break-keep text-[13px] leading-7 text-[var(--muted)]">
                      {signal.description}
                    </p>
                  </article>
                ))}
              </div>
            </div>
          </div>


          {isSummaryExpanded && (
            <div ref={summaryDetailRef} className="scroll-mt-24 mt-8 overflow-hidden rounded-[18px] border border-[#cbd3dd] bg-white shadow-[0_12px_38px_rgba(15,23,42,0.055)]">
              <div className="border-b border-[#d7dee7] bg-[#f7f9fb] px-7 py-5 sm:px-9">
                <p className="text-[11px] font-semibold tracking-[0.12em] text-[var(--muted)] uppercase">
                  Detailed Analysis
                </p>
                <h3 className="mt-2 text-[22px] font-semibold tracking-[-0.03em]">
                  Summary Agent Report
                </h3>
              </div>
              <div className="whitespace-pre-line break-keep [overflow-wrap:anywhere] px-7 py-8 text-[15px] leading-8 text-[var(--foreground)] sm:px-9">
                {briefing.ai_summary}
              </div>
            </div>
          )}

          <div className="mt-7 flex justify-center">
            <button
              type="button"
              onClick={() =>
                toggleReport(
                  isSummaryExpanded,
                  setIsSummaryExpanded,
                  summaryRef,
                  summaryDetailRef,
                )
              }
              aria-label={isSummaryExpanded ? "Summary Report 접기" : "Summary Report 펼치기"}
              aria-expanded={isSummaryExpanded}
              className="group inline-flex min-h-11 items-center gap-2 bg-transparent px-2 text-sm font-semibold text-[var(--primary)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--primary)]"
            >
              {isSummaryExpanded ? "Summary Report 접기" : "Summary Report 펼쳐보기"}
              <span
                aria-hidden="true"
                className={`text-[20px] font-bold text-black transition-transform duration-300 ${
                  isSummaryExpanded ? "rotate-180" : ""
                }`}
              >
                ↓
              </span>
            </button>
          </div>
        </div>
      </section>

      <section className="bg-[#fcfcfd]">
        <div className="fin-container pt-16 pb-16 md:pt-20">
          <div className="grid items-start gap-14 border-b border-[#c9d1db] pb-16 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
            <article ref={macroRef} className="scroll-mt-24">
              <p className="text-[11px] font-semibold tracking-[0.15em] text-[var(--primary)] uppercase">
                Macro Agent
              </p>

              <h2 className="mt-3 max-w-3xl text-[clamp(2rem,4vw,3.8rem)] leading-[1.08] font-semibold tracking-[-0.055em]">
                시장을 움직이는
                <br />
                주요 흐름.
              </h2>

              <div className="mt-10 overflow-hidden rounded-[16px] border border-[#cbd3dd] bg-white shadow-[0_10px_32px_rgba(15,23,42,0.045)]">
                <div className="border-b border-[#d7dee7] bg-[#f7f9fb] px-7 py-5">
                  <p className="text-[11px] font-semibold tracking-[0.12em] text-[var(--muted)] uppercase">
                    AI Analysis
                  </p>

                  <h3 className="mt-2 text-[22px] font-semibold tracking-[-0.03em]">
                    Macro Agent Report
                  </h3>
                </div>

                <div className="px-7 py-8">
                  <div className="grid gap-7">
                    <div>
                      <p className="text-[11px] font-semibold tracking-[0.1em] text-[var(--muted)] uppercase">
                        핵심 흐름
                      </p>
                      <p className="mt-3 text-[19px] font-semibold tracking-[-0.025em]">
                        {view.macroHeadline}
                      </p>
                    </div>

                    {macroFlows[1] && (
                      <div className="border-t border-[#d7dee7] pt-7">
                        <p className="text-[11px] font-semibold tracking-[0.1em] text-[var(--muted)] uppercase">
                          추가 흐름
                        </p>
                        <p className="mt-3 text-[17px] font-semibold tracking-[-0.02em]">
                          {macroFlows[1]}
                        </p>
                      </div>
                    )}

                    <div className="border-t border-[#d7dee7] pt-7">
                      <p className="text-[11px] font-semibold tracking-[0.12em] text-[var(--primary)] uppercase">
                        Report Note
                      </p>
                      <p className="mt-3 break-keep text-[14px] leading-7 text-[var(--muted)]">
                        {macroOverview}
                      </p>
                    </div>
                  </div>

                  {isMacroExpanded && (
                    <div ref={macroDetailRef} className="scroll-mt-24 mt-8 border-t border-[#d7dee7] pt-8">
                      <p className="mb-5 text-[11px] font-semibold tracking-[0.12em] text-[var(--muted)] uppercase">
                        Detailed Analysis
                      </p>
                      <div className="whitespace-pre-line break-keep [overflow-wrap:anywhere] text-[15px] leading-8 text-[var(--foreground)]">
                        {briefing.macro_analysis}
                      </div>
                    </div>
                  )}
                </div>
              </div>

              <div className="mt-7 flex justify-center">
                <button
                  type="button"
                  onClick={() =>
                    toggleReport(
                      isMacroExpanded,
                      setIsMacroExpanded,
                      macroRef,
                      macroDetailRef,
                    )
                  }
                  aria-label={isMacroExpanded ? "Macro Report 접기" : "Macro Report 펼치기"}
                  aria-expanded={isMacroExpanded}
                  className="group inline-flex min-h-11 items-center gap-2 bg-transparent px-2 text-sm font-semibold text-[var(--primary)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--primary)]"
                >
              {isMacroExpanded ? "Macro Report 접기" : "Macro Report 펼쳐보기"}
                  <span
                    aria-hidden="true"
                    className={`text-[20px] font-bold text-black transition-transform duration-300 ${
                      isMacroExpanded ? "rotate-180" : ""
                    }`}
                  >
                    ↓
                  </span>
                </button>
              </div>
            </article>

            <aside>
              <div className="flex items-start justify-between gap-5">
                <div>
                  <p className="text-[11px] font-semibold tracking-[0.15em] text-[var(--primary)] uppercase">
                    Agent Process
                  </p>

                  <h3 className="mt-3 text-[25px] font-semibold tracking-[-0.04em]">
                    브리핑 생성 과정
                  </h3>
                </div>

                <span className={`text-[11px] font-semibold ${overallTone.text}`}>
                  {view.knownCount ? `${view.successCount} / 4 성공` : "상태 미확인"}
                </span>
              </div>

              <p className="mt-4 max-w-md break-keep text-[13px] leading-6 text-[var(--muted)]">
                각 Agent가 역할별 분석을 수행한 뒤 Summary Agent가 결과를 하나의
                브리핑으로 정리합니다.
              </p>

              <ol className="mt-8 overflow-hidden rounded-[16px] border border-[#cbd3dd] bg-white px-6 shadow-[0_10px_32px_rgba(15,23,42,0.045)]">
                {agentSteps.map((agent, index) => (
                  <li
                    key={agent.name}
                    className="grid grid-cols-[44px_1fr] gap-5 border-b border-[#d7dee7] py-7 last:border-b-0 sm:grid-cols-[48px_1fr_auto]"
                  >
                    <span className="fin-tabular pt-0.5 text-[12px] font-semibold text-[var(--primary)]">
                      {agent.number}
                    </span>

                    <div>
                      <h4 className="text-[16px] font-semibold">{agent.name}</h4>

                      <p className="mt-2 break-keep text-[13px] leading-6 text-[var(--muted)]">
                        {agent.description}
                      </p>
                    </div>

                    <span className={`col-start-2 flex items-center gap-2 text-[10px] font-semibold sm:col-start-auto sm:justify-self-end ${toneClasses(view.agents[index].tone).text}`}>
                      <span className={`h-1.5 w-1.5 rounded-full ${toneClasses(view.agents[index].tone).dot}`} />
                      {view.agents[index].label}
                    </span>

                    {index < agentSteps.length - 1 && (
                      <span className="sr-only">다음 단계로 이동</span>
                    )}
                  </li>
                ))}
              </ol>
            </aside>
          </div>
        </div>
      </section>


      <section id="orchestration" className="fin-container scroll-mt-24 py-16 md:py-24">
        <SectionHeading label="Supervisor Orchestration" title="분석을 이끄는 판단의 흐름." description="저장된 라우팅 기록과 통합 검증 결과를 확인합니다. 실시간 실행 화면이 아닙니다." />
        <div className="mt-10 grid gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)]">
          <article className="rounded-[16px] border border-[#cbd3dd] bg-white p-6 md:p-8">
            <p className="fin-label">ROUTING HISTORY</p>
            <h3 className="mt-3 text-xl font-semibold">Supervisor 선택 기록</h3>
            <p className="mt-3 text-sm leading-6 text-[var(--muted)]">기록 순서대로 표시합니다. 각 선택의 성공 여부나 소요 시간은 기록되지 않습니다.</p>
            {orchestration.routes?.length ? <ol className="mt-6 divide-y divide-[#d7dee7]">
              {orchestration.routes.map((route, index) => <li key={index} className="grid grid-cols-[32px_1fr] gap-3 py-5">
                <span className="fin-tabular text-sm text-[var(--primary)]">{String(index + 1).padStart(2, "0")}</span>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="font-semibold capitalize">{route.agent} Agent</h4>
                    <span className={`text-xs font-semibold ${route.source === "fallback" ? "text-[var(--warning)]" : "text-[var(--primary)]"}`}>{route.source.toUpperCase()}</span>
                  </div>
                  <p className="mt-2 text-sm text-[var(--muted)]">{route.attempt === null ? "시도 번호 해당 없음" : `${route.attempt}차 선택${route.attempt > 1 ? " · 재선택" : ""}`} · {route.reason}</p>
                </div>
              </li>)}
            </ol> : <p className="mt-6 text-sm text-[var(--muted)]">확인 가능한 라우팅 기록이 없습니다.</p>}
            <p className="mt-4 text-xs leading-6 text-[var(--muted)]">SYSTEM: 시스템 규칙 · LLM: 모델 판단 · FALLBACK: 대체 라우팅. 라우팅 출처는 Agent의 최종 분석 상태와 다릅니다.</p>
          </article>
          <div className="space-y-6">
            <article className="rounded-[16px] border border-[#cbd3dd] bg-white p-6 md:p-8">
              <p className="fin-label">AGENT ATTEMPTS</p>
              <h3 className="mt-3 text-xl font-semibold">저장된 선택 횟수</h3>
              <div className="mt-6 divide-y divide-[#d7dee7]">{orchestration.agentAttempts.map(row => <div key={row.agent} className="flex items-center justify-between py-4"><span className="capitalize">{row.agent} Agent</span><span className="fin-tabular font-semibold">{row.count === null ? "미확인" : `${row.count}회`}</span></div>)}</div>
            </article>
            <article className="rounded-[16px] border border-[#cbd3dd] bg-white p-6 md:p-8">
              <p className="fin-label">CROSS VALIDATION</p>
              <div className="mt-3 flex flex-wrap items-center justify-between gap-3"><h3 className="text-xl font-semibold">통합 수집 검증</h3><span className={`text-xs font-semibold ${toneClasses(orchestration.crossState === "success" ? "positive" : orchestration.crossState === "error" ? "negative" : "neutral").text}`}>{orchestration.crossState.toUpperCase()}</span></div>
              <dl className="mt-6 space-y-3 text-sm"><div className="flex flex-wrap justify-between gap-2"><dt>Market 거래일</dt><dd>{orchestration.marketDate ?? "미확인"}</dd></div><div className="flex flex-wrap justify-between gap-2"><dt>Interest 거래일</dt><dd>{orchestration.interestDate ?? "미확인"}</dd></div></dl>
              {orchestration.issues?.length ? <ul className="mt-5 space-y-2 border-t border-[#d7dee7] pt-5 text-sm text-[var(--warning)]">{orchestration.issues.map((issue, index) => <li key={index}>{issue}</li>)}</ul> : <p className="mt-5 text-sm text-[var(--muted)]">{orchestration.crossState === "success" ? "저장된 통합 검증을 통과했습니다." : "검증 상세 정보가 없거나 확인되지 않았습니다."}</p>}
            </article>
          </div>
        </div>
      </section>

      <section
        ref={sectorRef}
        id="market"
        className="fin-container scroll-mt-24 py-16 md:py-24"
      >
        <SectionHeading
          label="Sector Agent"
          title="시장 데이터 분류"
          description="1개월·3개월·1년 수익률을 반영한 모멘텀 점수를 기준으로 종목 흐름을 분류했습니다."
        />

        {view.agents[1].state === "partial" && <p className="mt-5 text-[13px] text-[var(--warning)]">일부 데이터만 분석되었습니다.</p>}
        {sectorDistribution === null && <p className="mt-10 rounded-[16px] border border-[#cbd3dd] bg-[#f7f9fb] p-6 text-[14px] text-[var(--muted)]">구조화된 분류 정보가 없습니다. 저장된 상세 리포트를 확인하세요.</p>}
        <div className="mt-10 grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {sectorDistribution?.map((group) => {
            const tone = toneClasses(group.tone);

            return (
              <article
                key={group.title}
                className="min-h-[255px] rounded-[16px] border border-[#cbd3dd] bg-white p-6 shadow-[0_7px_24px_rgba(15,23,42,0.035)] transition-all duration-300 hover:-translate-y-1 hover:shadow-[0_12px_32px_rgba(15,23,42,0.06)]"
              >
                <div className="flex items-start justify-between">
                  <div>
                    <span
                      className={`block h-2.5 w-2.5 rounded-full ${tone.dot}`}
                    />

                    <h3 className="mt-5 text-[17px] font-semibold">
                      {group.title}
                    </h3>
                  </div>

                  <span
                    className={`fin-tabular text-[42px] font-semibold tracking-[-0.06em] ${tone.text}`}
                  >
                    {String(group.stocks.length).padStart(2, "0")}
                  </span>
                </div>

                <div className="mt-8 flex flex-wrap gap-2">
                  {group.stocks.map((stock) => (
                    <span
                      key={stock}
                      className={`rounded-[7px] border px-3 py-2 text-[12px] font-semibold ${tone.border} ${tone.background} ${tone.text}`}
                    >
                      {stock}
                    </span>
                  ))}
                </div>
              </article>
            );
          })}
        </div>


        {isSectorExpanded && (
          <div ref={sectorDetailRef} className="scroll-mt-24 mt-8 overflow-hidden rounded-[16px] border border-[#cbd3dd] bg-white shadow-[0_10px_32px_rgba(15,23,42,0.045)]">
            <div className="border-b border-[#d7dee7] bg-[#f7f9fb] px-7 py-5">
              <p className="text-[11px] font-semibold tracking-[0.12em] text-[var(--muted)] uppercase">
                Detailed Analysis
              </p>
              <h3 className="mt-2 text-[22px] font-semibold tracking-[-0.03em]">
                Sector Agent Report
              </h3>
            </div>
            <div className="whitespace-pre-line break-keep [overflow-wrap:anywhere] px-7 py-8 text-[15px] leading-8 text-[var(--foreground)]">
              {briefing.sector_analysis}
            </div>
          </div>
        )}

        <div className="mt-7 flex justify-center">
          <button
            type="button"
            onClick={() =>
              toggleReport(
                isSectorExpanded,
                setIsSectorExpanded,
                sectorRef,
                sectorDetailRef,
              )
            }
            aria-label={isSectorExpanded ? "Sector Report 접기" : "Sector Report 펼치기"}
            aria-expanded={isSectorExpanded}
            className="group inline-flex min-h-11 items-center gap-2 bg-transparent px-2 text-sm font-semibold text-[var(--primary)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--primary)]"
          >
              {isSectorExpanded ? "Sector Report 접기" : "Sector Report 펼쳐보기"}
            <span
              aria-hidden="true"
              className={`text-[20px] font-bold text-black transition-transform duration-300 ${
                isSectorExpanded ? "rotate-180" : ""
              }`}
            >
              ↓
            </span>
          </button>
        </div>
      </section>

      <section
        id="focus"
        className="border-y border-[#c8d0da] bg-[#fafbfc]"
      >
        <div
          ref={interestRef}
          className="fin-container scroll-mt-24 py-16 md:py-24"
        >
          <SectionHeading
            label="Interest Agent"
            title={historical ? "당시의 관심 종목" : "오늘의 관심 종목"}
            description="급등률과 뉴스 언급을 기준으로 수집 시점의 관심 종목을 정리했습니다."
          />

          {view.agents[2].state === "partial" && <p className="mt-5 text-[13px] text-[var(--warning)]">일부 데이터만 분석되었습니다.</p>}
          <div className="mt-10 overflow-hidden rounded-[16px] border border-[#cbd3dd] bg-white shadow-[0_10px_32px_rgba(15,23,42,0.045)]">
            <div className="hidden grid-cols-[56px_minmax(0,1.1fr)_minmax(0,0.8fr)_minmax(0,0.7fr)_minmax(0,0.8fr)_110px] gap-5 border-b border-[#cbd3dd] bg-[#f4f6f8] px-6 py-4 text-[11px] font-semibold tracking-[0.08em] text-[var(--muted)] uppercase lg:grid">
              <span>Rank</span>
              <span>종목</span>
              <span>현재가</span>
              <span>등락률</span>
              <span>유형</span>
              <span>관심도 점수</span>
            </div>

            {(!interestStocks || interestStocks.length === 0) && (
              <div className="px-6 py-12 text-center text-[14px] text-[var(--muted)]">
                {interestStocks === null ? "구조화된 관심 종목 정보가 없습니다. 저장된 상세 리포트를 확인하세요." : "저장된 관심 종목이 없습니다."}
              </div>
            )}

            {interestStocks?.map((stock) => (
              <div
                key={`${stock.ticker}-${stock.rank}`}
                className="group grid min-w-0 grid-cols-2 gap-4 border-b border-[#d7dee7] px-4 py-6 sm:px-6 transition-colors last:border-b-0 hover:bg-[#f8fafc] lg:grid-cols-[56px_minmax(0,1.1fr)_minmax(0,0.8fr)_minmax(0,0.7fr)_minmax(0,0.8fr)_110px] lg:items-center"
              >
                <span className="fin-tabular text-[13px] font-semibold text-[var(--primary)]">
                  {stock.rank}
                </span>

                <div>
                  <p className="text-[16px] font-semibold">{stock.name}</p>

                  <p className="mt-1 text-[11px] text-[var(--muted)]">
                    {stock.ticker}
                  </p>
                </div>

                <p className="fin-tabular text-[14px] font-semibold">
                  <span className="block text-xs font-normal text-[var(--muted)] lg:hidden">현재가</span>{stock.currentPrice}
                  <span className="block mt-1 text-[11px] font-normal text-[var(--muted)]">{stock.priceDate ?? "거래일 미확인"}</span>
                </p>

                <p
                  className={`fin-tabular text-[15px] font-semibold ${
                    stock.change !== null && stock.change < 0
                      ? "text-[var(--negative)]"
                      : stock.change !== null && stock.change > 0
                        ? "text-[var(--positive)]"
                        : "text-[var(--muted)]"
                  }`}
                >
                  <span className="block text-xs font-normal text-[var(--muted)] lg:hidden">등락률</span>{stock.changeLabel}
                </p>

                <div>
                  <span className="inline-flex rounded-full border border-[#cce4da] bg-[var(--positive-soft)] px-3 py-1.5 text-[11px] font-semibold text-[var(--positive)]">
                    {stock.type}
                  </span>
                </div>

                <div>
                  <span className="block text-xs text-[var(--muted)] lg:hidden">관심도 점수</span><p className="fin-tabular text-[17px] font-semibold text-[var(--primary)]">{stock.score.toFixed(2)}</p>
                  <p className="mt-1 text-[11px] text-[var(--muted)]">뉴스 {stock.newsCount}회</p>
                </div>
                {stock.newsEvidence.length > 0 && <details className="col-span-2 lg:col-span-6 border-t border-[#d7dee7] pt-3 text-[12px] text-[var(--muted)]">
                  <summary className="cursor-pointer font-semibold text-[var(--primary)]">선정 근거 보기</summary>
                  <ul className="mt-2 list-disc space-y-1 pl-5">{stock.newsEvidence.map((headline, index) => <li key={index}>{headline}</li>)}</ul>
                </details>}
              </div>
            ))}
          </div>

          <p className="mt-5 max-w-2xl break-keep text-[12px] leading-6 text-[var(--muted)]">
            관심도 점수는 백엔드가 산출한 참고 지표이며 주가 이력이나 투자 추천이 아닙니다.
          </p>


          {isInterestExpanded && (
            <div ref={interestDetailRef} className="scroll-mt-24 mt-8 overflow-hidden rounded-[16px] border border-[#cbd3dd] bg-white shadow-[0_10px_32px_rgba(15,23,42,0.045)]">
              <div className="border-b border-[#d7dee7] bg-[#f7f9fb] px-7 py-5">
                <p className="text-[11px] font-semibold tracking-[0.12em] text-[var(--muted)] uppercase">
                  Detailed Analysis
                </p>
                <h3 className="mt-2 text-[22px] font-semibold tracking-[-0.03em]">
                  Interest Agent Report
                </h3>
              </div>
              <div className="whitespace-pre-line break-keep [overflow-wrap:anywhere] px-7 py-8 text-[15px] leading-8 text-[var(--foreground)]">
                {briefing.interest_analysis}
              </div>
            </div>
          )}

          <div className="mt-7 flex justify-center">
            <button
              type="button"
              onClick={() =>
                toggleReport(
                  isInterestExpanded,
                  setIsInterestExpanded,
                  interestRef,
                  interestDetailRef,
                )
              }
              aria-label={isInterestExpanded ? "Interest Report 접기" : "Interest Report 펼치기"}
              aria-expanded={isInterestExpanded}
              className="group inline-flex min-h-11 items-center gap-2 bg-transparent px-2 text-sm font-semibold text-[var(--primary)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--primary)]"
            >
              {isInterestExpanded ? "Interest Report 접기" : "Interest Report 펼쳐보기"}
              <span
                aria-hidden="true"
                className={`text-[20px] font-bold text-black transition-transform duration-300 ${
                  isInterestExpanded ? "rotate-180" : ""
                }`}
              >
                ↓
              </span>
            </button>
          </div>
        </div>
      </section>

      <section id="decision" className="fin-container scroll-mt-24 py-16 md:py-24">
        <SectionHeading label="Decision Agent" title="분석에서 판단으로." description="저장된 판단 결과와 모의 거래 제안의 상태를 확인합니다." />
        <div className="mt-10 grid gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)]">
          <article className="min-w-0 rounded-[16px] border border-[#cbd3dd] bg-white p-6 md:p-8">
            <p className="fin-label">DECISION RESULT</p>
            <h3 className="mt-4 text-[32px] font-semibold tracking-[-0.04em] text-[var(--primary)]">{decisionView.decision?.action.replaceAll("_", " ") ?? "UNKNOWN"}</h3>
            <p className="mt-3 text-sm text-[var(--muted)]">{decisionView.decision ? { HOLD: "관찰 유지", RESEARCH: "기존 데이터 추가 확인", PROPOSE_TRADE: "모의 거래 제안 판단", NO_ACTION: "추가 행동 없음" }[decisionView.decision.action] : "확인 가능한 판단 기록이 없습니다."}</p>
            {decisionView.decision && <div className="mt-6 border-t border-[#d7dee7] pt-6">
              <p className="fin-label">DECISION REASON</p>
              <p className="mt-3 whitespace-pre-wrap break-words text-sm leading-7 text-[var(--foreground-soft)]">{decisionView.decision.reason}</p>
            </div>}
            {decisionView.decision?.action === "RESEARCH" && <div className="mt-6 border-t border-[#d7dee7] pt-6">
              <p className="fin-label">RESEARCH RESULT</p>
              {decisionView.research ? <><p className="mt-3 text-sm leading-7">기존 수집 데이터의 존재 여부를 재확인했습니다. 신규 외부 조사는 수행하지 않았습니다.</p><p className="mt-3 text-sm text-[var(--muted)]">뉴스 {decisionView.research.news}건 · 시장 {decisionView.research.market}개 · 관심 후보 {decisionView.research.interest}개</p></> : <p className="mt-3 text-sm text-[var(--muted)]">추가 확인 결과 미확인</p>}
            </div>}
          </article>
          <article className="min-w-0 rounded-[16px] border border-[#cbd3dd] bg-white p-6 md:p-8">
            <p className="fin-label">HUMAN-IN-THE-LOOP</p>
            <h3 className="mt-3 text-xl font-semibold">거래 실행 통제</h3>
            <dl className="mt-6 divide-y divide-[#d7dee7] text-sm">
              <div className="flex flex-wrap justify-between gap-2 py-4"><dt>거래 제안</dt><dd className="font-semibold">{{awaiting_approval: "승인 대기", rejected: "재검증 거절", none: "없음", unknown: "미확인"}[decisionView.proposalState]}</dd></div>
              <div className="flex flex-wrap justify-between gap-2 py-4"><dt>사용자 승인</dt><dd>{decisionView.proposalState === "awaiting_approval" ? "대기 · 승인 기능 미연결" : decisionView.proposalState === "none" || decisionView.proposalState === "rejected" ? "해당 없음" : "미확인"}</dd></div>
              <div className="flex flex-wrap justify-between gap-2 py-4"><dt>자동 거래 실행</dt><dd>허용하지 않음</dd></div>
              <div className="flex flex-wrap justify-between gap-2 py-4"><dt>저장된 제안 실행 상태</dt><dd>{decisionView.proposal ? "미실행" : "해당 없음 / 미확인"}</dd></div>
            </dl>
            {decisionView.proposal && <div className="mt-4 border-t border-[#d7dee7] pt-5">
              <p className="font-semibold text-[var(--primary)]">{decisionView.proposal.ticker} · {decisionView.proposal.side === "BUY" ? "매수" : "매도"} 제안</p>
              <p className="mt-2 text-sm text-[var(--muted)]">수량 미정</p>
              <p className="mt-3 break-words text-sm leading-7">{decisionView.proposal.evidence[0]}</p>
            </div>}
            {decisionView.rejectionReason && <p className="mt-4 break-words text-sm leading-7 text-[var(--warning)]">{decisionView.rejectionReason}</p>}
            <p className="mt-5 border-t border-[#d7dee7] pt-5 text-xs leading-6 text-[var(--muted)]">모든 매수·매도에는 사용자의 명시적 승인이 필요합니다. 현재는 저장된 제안의 조회만 지원하며 승인 및 주문 실행 기능은 연결되지 않았습니다.</p>
          </article>
        </div>
      </section>

      <section
        id="news"
        ref={newsSectionRef}
        className="fin-container scroll-mt-[92px] py-16 md:py-24"
      >
        <div className="grid gap-12 lg:grid-cols-[0.42fr_1fr]">
          <div>
            <p className="text-[11px] font-semibold tracking-[0.16em] text-[var(--primary)] uppercase">
              News Sources
            </p>

            <h2 className="mt-3 text-[34px] font-semibold tracking-[-0.055em] md:text-[44px]">
              분석에 사용된
              <br />
              주요 뉴스
            </h2>

            <p className="mt-6 max-w-sm text-[14px] leading-7 text-[var(--muted)]">
              각 뉴스는 원문으로 바로 이동할 수 있으며 새 탭에서 열립니다.
            </p>

          </div>

          <div>
            <div className="overflow-hidden rounded-[16px] border border-[#cbd3dd] bg-white px-6 shadow-[0_10px_32px_rgba(15,23,42,0.04)]">
              {visibleNews.map((news, index) => {
                const sourceParts = news.source.trim().split(/\s+/);
                const sourceName = sourceParts[0] ?? news.source;
                const category =
                  sourceParts.length > 1
                    ? sourceParts.slice(1).join(" ")
                    : "시장";

                return (
                  <a
                    key={`${news.link}-${index}`}
                    ref={(element) => {
                      newsItemRefs.current[index] = element;
                    }}
                    href={news.link}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="group grid scroll-mt-[92px] gap-4 border-b border-[#d7dee7] py-7 last:border-b-0 sm:grid-cols-[66px_76px_1fr_90px_24px] sm:items-center"
                  >
                    <span className="fin-tabular text-[12px] font-semibold text-[var(--muted)]">
                      {String(index + 1).padStart(2, "0")}
                    </span>

                    <span className="text-[11px] font-semibold text-[var(--muted)]">
                      {category}
                    </span>

                    <h3 className="text-[16px] leading-7 font-medium transition-transform duration-200 group-hover:translate-x-1 group-hover:text-[var(--primary)]">
                      {news.title}
                    </h3>

                    <span className="text-[12px] text-[var(--muted)]">
                      {sourceName}
                    </span>

                    <span className="text-[15px] text-[var(--muted)] transition-transform group-hover:translate-x-1">
                      ↗
                    </span>
                  </a>
                );
              })}
            </div>

            {briefing.news_data.length > NEWS_BATCH_SIZE && (
              <>
                <div className="mt-7 flex justify-center">
                  <button
                    type="button"
                    onClick={handleNewsToggle}
                    aria-label={
                      hasMoreNews
                        ? "뉴스 더 보기"
                        : "뉴스 목록 처음 상태로 접기"
                    }
                    aria-expanded={isNewsExpanded}
                    className="group inline-flex min-h-11 items-center gap-2 bg-transparent px-2 text-sm font-semibold text-[var(--primary)] hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--primary)]"
                  >
                    {hasMoreNews ? "뉴스 더 보기" : "뉴스 접기"}
                    <span
                      aria-hidden="true"
                      className={`text-[20px] font-bold text-black transition-transform duration-300 ${
                        hasMoreNews ? "" : "rotate-180"
                      }`}
                    >
                      ↓
                    </span>
                  </button>
                </div>

                <p className="mt-3 text-center text-[11px] font-medium text-[var(--muted)]">
                  {hasMoreNews
                    ? `${Math.min(
                        visibleNewsCount,
                        briefing.news_data.length,
                      )} / ${briefing.news_data.length}개 표시 중`
                    : "전체 뉴스 표시 중 · 버튼을 누르면 접힙니다"}
                </p>
              </>
            )}
          </div>
        </div>
      </section>

      <footer className="border-t border-[#c8d0da] bg-[#f4f7fa]">
        <div className="fin-container py-11">
          <div className="flex flex-col justify-between gap-8 border-b border-[#d3dae3] pb-10 sm:flex-row sm:items-end">
            <div>
              <p className="text-[23px] font-semibold tracking-[-0.05em]">
                FinSight
              </p>

              <p className="mt-2 text-[13px] text-[var(--muted)]">
                시장을 더 짧고 명확하게.
              </p>
            </div>

            <nav className="flex flex-wrap gap-7 text-[13px] font-medium text-[var(--muted)]">
              <a
                href="#overview"
                className="transition-colors hover:text-[var(--foreground)]"
              >
                Overview
              </a>

              <a
                href="#market"
                className="transition-colors hover:text-[var(--foreground)]"
              >
                Market
              </a>

              <a
                href="#focus"
                className="transition-colors hover:text-[var(--foreground)]"
              >
                Focus
              </a>

              <a
                href="#news"
                className="transition-colors hover:text-[var(--foreground)]"
              >
                News
              </a>
            </nav>
          </div>

          <div className="flex flex-col justify-between gap-3 pt-6 text-[11px] leading-5 text-[var(--muted)] sm:flex-row">
            <p>© 2026 FinSight.</p>

            <p>
              본 서비스의 정보는 투자 참고용이며 최종 판단은 사용자에게
              있습니다.
            </p>
          </div>
        </div>
      </footer>
    </main>
  );
}
