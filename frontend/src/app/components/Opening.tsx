"use client";

import { useEffect, useRef, useState } from "react";

interface OpeningProps {
  onExitStart: () => void;
  onComplete: () => void;
}

type Phase = "scatter" | "gather" | "reveal" | "settle" | "exit";

const words = [
  ["MARKET NEWS", 19, 19, 22], ["STOCK DATA", 78, 17, 18],
  ["MACRO", 25, 38, 32], ["MOMENTUM", 77, 38, 21],
  ["NEWS", 16, 64, 38], ["SECTOR", 73, 65, 31],
  ["AI AGENTS", 28, 82, 22], ["BRIEFING", 78, 83, 27],
  ["INTEREST", 50, 12, 16], ["DECISION", 50, 88, 17],
  ["ECONOMY", 50, 28, 22], ["ANALYSIS", 50, 72, 22],
] as const;

export default function Opening({ onExitStart, onComplete }: OpeningProps) {
  const [phase, setPhase] = useState<Phase>("scatter");
  const finishRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    let finished = false;
    let exiting = false;
    const timers: number[] = [];
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const clear = () => timers.forEach((timer) => window.clearTimeout(timer));
    const exit = () => {
      if (exiting) return;
      exiting = true;
      setPhase("exit");
      onExitStart();
    };
    const finish = () => {
      if (finished) return;
      finished = true;
      clear();
      exit();
      document.body.style.overflow = previousOverflow;
      onComplete();
    };
    finishRef.current = finish;
    const schedule = (callback: () => void, ms: number) => {
      timers.push(window.setTimeout(callback, ms));
    };
    const handleMotion = () => { if (motion.matches) finish(); };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") finish();
    };
    motion.addEventListener("change", handleMotion);
    window.addEventListener("keydown", handleKey);
    if (motion.matches) {
      schedule(finish, 0);
    } else {
      schedule(() => setPhase("gather"), 850);
      schedule(() => setPhase("reveal"), 1900);
      schedule(() => setPhase("settle"), 2450);
      schedule(exit, 3050);
      schedule(finish, 3750);
    }
    return () => {
      clear();
      finishRef.current = null;
      motion.removeEventListener("change", handleMotion);
      window.removeEventListener("keydown", handleKey);
      document.body.style.overflow = previousOverflow;
    };
  }, [onExitStart, onComplete]);

  const gathering = phase !== "scatter";
  const revealed = phase === "reveal" || phase === "settle" || phase === "exit";
  const exiting = phase === "exit";

  return (
    <div className={`fixed inset-0 z-[9999] overflow-hidden bg-[#fafafa] text-[var(--foreground)] transition-all duration-700 ease-[cubic-bezier(0.76,0,0.24,1)] motion-reduce:transition-none ${exiting ? "pointer-events-none -translate-y-2 opacity-0" : "opacity-100"}`}>
      <div aria-hidden="true" className="absolute inset-0">
        {words.map(([label, x, y, size], index) => (
          <span key={label}
            className="absolute whitespace-nowrap font-semibold tracking-[-0.035em] ease-[cubic-bezier(0.76,0,0.24,1)] motion-reduce:transition-none"
            style={{
              left: gathering ? "50%" : `${x}%`,
              top: gathering ? "50%" : `${y}%`,
              fontSize: `clamp(9px, ${size / 12}vw, ${size}px)`,
              color: index % 3 === 0 ? "var(--primary)" : "var(--foreground)",
              opacity: revealed ? 0 : gathering ? 0.15 : 0.82,
              transform: `translate(-50%, -50%) scale(${gathering ? 0.35 : 1})`,
              filter: revealed ? "blur(8px)" : "blur(0px)",
              transitionProperty: "left, top, opacity, transform, filter",
              transitionDuration: `${revealed ? 300 : 740 + (index % 4) * 55}ms`,
              transitionDelay: phase === "gather" ? `${(index % 5) * 25}ms` : "0ms",
            }}>
            {label}
          </span>
        ))}
      </div>
      <div aria-hidden="true" className={`absolute left-1/2 top-1/2 h-px -translate-x-1/2 bg-[var(--primary)] transition-all duration-500 ${phase === "gather" ? "w-24 opacity-100" : "w-0 opacity-0"}`} />
      <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
        <div className={`flex flex-col items-center transition-all duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none ${!revealed ? "translate-y-3 scale-95 opacity-0" : exiting ? "-translate-y-3 opacity-0" : phase === "reveal" ? "scale-[1.025] opacity-100" : "scale-100 opacity-100"}`}>
          <p className="mb-4 text-[9px] font-semibold tracking-[0.23em] text-[var(--muted)] sm:text-[11px]">INFORMATION INTO INTELLIGENCE</p>
          <h1 className="text-[clamp(3.6rem,9vw,7.5rem)] font-semibold leading-none tracking-[-0.075em]">FinSight</h1>
          <div aria-hidden="true" className={`mt-6 h-px bg-[var(--primary)] transition-all duration-500 ${revealed ? "w-32 md:w-44" : "w-0"}`} />
          <p className="mt-5 text-[10px] font-semibold tracking-[0.25em] text-[var(--muted)]">AI MARKET INTELLIGENCE</p>
        </div>
      </div>
      <p aria-hidden="true" className={`absolute bottom-16 left-1/2 -translate-x-1/2 whitespace-nowrap text-[9px] font-semibold tracking-[0.16em] text-[var(--muted)] transition-opacity duration-300 ${revealed ? "opacity-0" : "opacity-100"}`}>
        {phase === "scatter" ? "INFORMATION · FILTERING · INSIGHT" : "PROCESSING INFORMATION"}
      </p>
      <button type="button" onClick={() => finishRef.current?.()} className="absolute right-6 bottom-6 rounded-md px-3 py-2 text-[12px] font-medium text-[var(--muted)] hover:text-[var(--primary)] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[var(--primary)]">
        Skip →
      </button>
    </div>
  );
}
