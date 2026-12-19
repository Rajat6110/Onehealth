"use client";
import { useCallback, useEffect, useState } from "react";

/**
 * A short entry sequence: four surveillance streams converge and resolve into the Sentinel rings.
 * Shown once per browser session, skippable (click, Escape, or the Skip button), never shown when the
 * person prefers reduced motion or the page is driven by automation. A pre-paint script in the root
 * layout hides it immediately in those cases, so the page never flashes behind it.
 */
import { INTRO_KEY as KEY } from "./boot";
const TOTAL_MS = 2100;
const EXIT_MS = 520;

const STREAMS = [
  { label: "Clinical", color: "#C95353", d: "M-40 110 C 260 90, 380 200, 600 290" },
  { label: "Wastewater", color: "#3575A3", d: "M-40 230 C 240 220, 420 260, 600 296" },
  { label: "Animal health", color: "#D99B37", d: "M-40 370 C 250 380, 420 330, 600 304" },
  { label: "Environment", color: "#176B68", d: "M-40 490 C 260 510, 400 400, 600 310" },
];

export function SentinelIntro() {
  const [phase, setPhase] = useState<"off" | "play" | "exit">("off");

  const finish = useCallback(() => {
    try { sessionStorage.setItem(KEY, "1"); } catch { /* storage may be unavailable */ }
    document.documentElement.dataset.intro = "done";
    setPhase("off");
  }, []);
  const skip = useCallback(() => setPhase((p) => (p === "play" ? "exit" : p)), []);

  useEffect(() => {
    if (document.documentElement.dataset.intro !== "play") return;
    setPhase("play");
    const t1 = window.setTimeout(() => setPhase((p) => (p === "play" ? "exit" : p)), TOTAL_MS);
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" || e.key === "Enter" || e.key === " ") skip(); };
    window.addEventListener("keydown", onKey);
    return () => { window.clearTimeout(t1); window.removeEventListener("keydown", onKey); };
  }, [skip]);

  useEffect(() => {
    if (phase !== "exit") return;
    const t = window.setTimeout(finish, EXIT_MS);
    return () => window.clearTimeout(t);
  }, [phase, finish]);

  return (
    <div className="ohs-intro" data-phase={phase} onClick={skip} role="presentation">
      <svg viewBox="0 0 1200 600" preserveAspectRatio="xMidYMid slice" className="absolute inset-0 h-full w-full" aria-hidden>
        <defs>
          <pattern id="intro-grid" width="40" height="40" patternUnits="userSpaceOnUse">
            <path d="M40 0H0V40" fill="none" stroke="#DCE4E8" strokeWidth="0.6" />
          </pattern>
        </defs>
        <rect width="1200" height="600" fill="url(#intro-grid)" className="ohs-intro-grid" />
        {STREAMS.map((s, i) => (
          <g key={s.label}>
            <path d={s.d} pathLength={1} fill="none" stroke={s.color} strokeWidth="2.2" strokeLinecap="round"
              className="ohs-intro-stream" style={{ animationDelay: `${i * 90}ms` }} />
            <text x="200" y={[104, 214, 352, 456][i]} className="ohs-intro-label" style={{ animationDelay: `${120 + i * 90}ms` }} fill={s.color}>{s.label}</text>
          </g>
        ))}
        <circle cx="600" cy="300" r="10" fill="none" stroke="#176B68" strokeWidth="1.5" className="ohs-intro-pulse" />
        <g transform="translate(552 252) scale(3)">
          <circle cx="12" cy="13" r="7.5" pathLength={1} fill="none" stroke="#176B68" strokeWidth="1.3" className="ohs-intro-ring" style={{ animationDelay: "760ms" }} />
          <circle cx="20" cy="13" r="7.5" pathLength={1} fill="none" stroke="#3575A3" strokeWidth="1.3" className="ohs-intro-ring" style={{ animationDelay: "840ms" }} />
          <circle cx="16" cy="20" r="7.5" pathLength={1} fill="none" stroke="#D99B37" strokeWidth="1.3" className="ohs-intro-ring" style={{ animationDelay: "920ms" }} />
        </g>
      </svg>
      <div className="ohs-intro-word">
        <p className="text-[28px] font-semibold tracking-tight text-ink sm:text-[34px]">OneHealth Sentinel</p>
        <p className="mt-1 text-sm text-muted">Four kinds of evidence, one place to weigh them.</p>
      </div>
      <button type="button" onClick={(e) => { e.stopPropagation(); skip(); }}
        className="absolute bottom-6 right-6 rounded-md border border-line bg-surface/80 px-3 py-1.5 text-xs font-medium text-muted backdrop-blur hover:text-ink">
        Skip intro
      </button>
    </div>
  );
}

