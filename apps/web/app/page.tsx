import type { CSSProperties } from "react";
import Link from "next/link";
import { Logo } from "@/components/layout/logo";
import { SignalWeave } from "./landing-weave";

const CAPABILITIES = [
  ["Multi-source intelligence", "Wastewater, clinical aggregates, animal-health reports, environmental samples and genomic metadata mapped to one validated observation model, each record carrying its source and provenance."],
  ["Statistical detection first", "Seasonally adjusted robust z-scores, EWMA, CUSUM, STL and change-point tests flag anomalies before any language model is involved."],
  ["Evidence-bound agents", "Specialist agents investigate with read-only tools. Every finding cites stored evidence; an independent verifier rejects anything that outruns it."],
  ["Adaptive surveillance", "An information-gain optimiser recommends which registered sites to sample next, under a budget, with every choice explained."],
  ["Human review by design", "Investigations, sampling plans and reports stay in draft until a qualified reviewer approves them. Nothing is declared automatically."],
  ["Research-grade evaluation", "Versioned synthetic benchmarks with ground truth, chronological and geographic hold-outs, and reproducible experiments."],
];

export default function Landing() {
  return (
    <div className="min-h-screen bg-canvas">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <div className="flex items-center gap-2"><Logo className="h-7 w-7" /><span className="font-semibold tracking-tight">OneHealth Sentinel</span></div>
        <nav className="flex items-center gap-2 text-sm">
          <a href="#how" className="hidden px-3 py-1.5 text-muted hover:text-ink sm:block">How it works</a>
          <a href="#responsible" className="hidden px-3 py-1.5 text-muted hover:text-ink sm:block">Responsible use</a>
          <Link href="/login" className="rounded-md border border-line bg-surface px-3 py-1.5 font-medium hover:bg-canvas">Sign in</Link>
          <Link href="/login?demo=1" className="rounded-md bg-accent px-3 py-1.5 font-medium text-white hover:bg-[#12524f]">Open demo</Link>
        </nav>
      </header>

      <section className="mx-auto grid max-w-6xl items-center gap-10 px-6 pb-16 pt-8 lg:grid-cols-[1.05fr_1fr]">
        <div>
          <h1 className="reveal text-4xl font-semibold leading-[1.1] tracking-tight text-ink sm:text-5xl">Connecting the signals before they become the story.</h1>
          <p className="reveal mt-5 max-w-xl text-base leading-relaxed text-muted" style={{ "--d": "120ms" } as CSSProperties}>
            A hospital laboratory sees more unusual infections. A wastewater plant measures rising pathogen concentrations. A veterinary network reports an animal-health event nearby.
            Each observation is incomplete on its own. OneHealth Sentinel connects them, weighs their reliability, lays out competing explanations, and shows where more evidence would help most.
          </p>
          <div className="reveal mt-7 flex flex-wrap gap-3" style={{ "--d": "220ms" } as CSSProperties}>
            <Link href="/login?demo=1" className="pressable rounded-md bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-[#12524f]">Explore the synthetic demo</Link>
            <a href="#how" className="rounded-md border border-line bg-surface px-4 py-2.5 text-sm font-medium hover:bg-canvas">See the investigation workflow</a>
          </div>
          <p className="mt-4 text-xs text-muted">The demo workspace uses clearly labelled simulated data in a fictional region.</p>
        </div>
        <SignalWeave />
      </section>

      <section className="border-y border-line bg-surface">
        <div className="mx-auto grid max-w-6xl gap-8 px-6 py-14 md:grid-cols-3">
          {[["Human health", "Aggregated clinical counts, test volumes and positivity. No patient-level records.", "#C95353"],
            ["Animal health", "Official-format animal-disease event reports, species and outbreak status.", "#D99B37"],
            ["Environment", "Wastewater and environmental sampling, with site metadata and sampling frequency.", "#176B68"]].map(([t, d, c]) => (
            <div key={t}>
              <div className="mb-3 h-1 w-10 rounded" style={{ background: c }} />
              <h3 className="font-semibold">{t}</h3>
              <p className="mt-1.5 text-sm leading-relaxed text-muted">{d}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="mx-auto max-w-6xl px-6 py-16">
        <h2 className="text-2xl font-semibold tracking-tight">What the platform does</h2>
        <div className="mt-8 grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-2 lg:grid-cols-3">
          {CAPABILITIES.map(([t, d]) => (
            <div key={t} className="bg-surface p-5">
              <h3 className="text-sm font-semibold">{t}</h3>
              <p className="mt-2 text-sm leading-relaxed text-muted">{d}</p>
            </div>
          ))}
        </div>
      </section>

      <section id="how" className="bg-night text-white">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <h2 className="text-2xl font-semibold tracking-tight">An investigation, step by step</h2>
          <ol className="mt-8 grid gap-4 md:grid-cols-4">
            {[["Detect", "A detector ensemble flags a seasonally unusual week and stores it as a signal, with its uncertainty broken into parts."],
              ["Investigate", "A coordinator routes only the relevant specialists. Each queries data through controlled tools and registers evidence."],
              ["Weigh", "An epidemiology agent compares competing explanations — seasonality, sampling changes, instrument error, genuine activity."],
              ["Verify & review", "A verifier checks every claim against stored evidence. A qualified reviewer decides what happens next."]].map(([t, d], i) => (
              <li key={t} className="rounded-lg border border-white/10 p-5">
                <span className="num text-xs text-white/50">0{i + 1}</span>
                <h3 className="mt-1 font-semibold">{t}</h3>
                <p className="mt-2 text-sm leading-relaxed text-white/70">{d}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="mx-auto grid max-w-6xl gap-10 px-6 py-16 md:grid-cols-2">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Research and evaluation</h2>
          <p className="mt-3 text-sm leading-relaxed text-muted">
            Four architectures are compared on identical, versioned benchmarks: fixed statistical rules, a single summarising agent, specialised agents, and the full
            pipeline with verification and adaptive sampling. Metrics cover detection (precision, recall, PR-AUC, lead time), calibration, unsupported-claim rate and cost.
          </p>
        </div>
        <div id="responsible">
          <h2 className="text-2xl font-semibold tracking-tight">Privacy and responsible use</h2>
          <ul className="mt-3 space-y-2 text-sm text-muted">
            <li>Aggregated data only; small cells are suppressed and personal-identifier columns are rejected at upload.</li>
            <li>No individual diagnosis, no treatment advice, no automatic outbreak declarations.</li>
            <li>AI text is labelled as draft and kept apart from source records and model outputs.</li>
            <li>Every consequential action is attributed and written to the audit log.</li>
          </ul>
        </div>
      </section>

      <footer className="border-t border-line bg-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-6 text-xs text-muted">
          <span>OneHealth Sentinel — research prototype for qualified public-health professionals.</span>
          <span className="flex flex-wrap gap-4">
            <a className="hover:text-ink" href="https://www.cdc.gov/nwss/" target="_blank" rel="noreferrer">CDC NWSS</a>
            <a className="hover:text-ink" href="https://wahis.woah.org/" target="_blank" rel="noreferrer">WOAH WAHIS</a>
            <a className="hover:text-ink" href="https://www.who.int/data/gho/data/themes/topics/global-antimicrobial-resistance-surveillance-system-glass" target="_blank" rel="noreferrer">WHO GLASS</a>
            <a className="hover:text-ink" href="https://www.ncbi.nlm.nih.gov/pathogens/" target="_blank" rel="noreferrer">NCBI Pathogen Detection</a>
            <a className="hover:text-ink" href="https://idsp.mohfw.gov.in/" target="_blank" rel="noreferrer">IDSP</a>
          </span>
        </div>
      </footer>
    </div>
  );
}
