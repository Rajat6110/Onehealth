"use client";
import clsx from "clsx";
import { AlertTriangle, FlaskConical, Inbox, Loader2, RefreshCw } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useCountUp } from "@/lib/motion";

export const cx = clsx;

type BtnVariant = "primary" | "secondary" | "ghost" | "danger";
export function Button({ variant = "secondary", size = "md", loading, className, children, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: BtnVariant; size?: "sm" | "md"; loading?: boolean }) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || loading}
      className={cx(
        "pressable inline-flex items-center justify-center gap-1.5 rounded-md font-medium disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3.5 text-sm",
        variant === "primary" && "bg-accent text-white hover:bg-[#12524f]",
        variant === "secondary" && "border border-line bg-surface text-ink hover:bg-canvas",
        variant === "ghost" && "text-muted hover:bg-canvas hover:text-ink",
        variant === "danger" && "border border-critical/30 bg-critical-soft text-critical hover:bg-critical hover:text-white",
        className,
      )}
    >
      {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function Card({ title, subtitle, actions, children, className, bodyClassName }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClassName?: string;
}) {
  return (
    <section className={cx("rounded-lg border border-line bg-surface", className)}>
      {(title || actions) && (
        <header className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div>
            {title && <h2 className="text-sm font-semibold text-ink">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-muted">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cx("p-4", bodyClassName)}>{children}</div>
    </section>
  );
}

const TONES = {
  neutral: "bg-canvas text-muted border-line",
  accent: "bg-accent-soft text-accent border-accent/20",
  info: "bg-secondary-soft text-secondary border-secondary/20",
  warning: "bg-warning-soft text-[#8a5a12] border-warning/30",
  critical: "bg-critical-soft text-critical border-critical/25",
  synthetic: "bg-synthetic-soft text-synthetic border-synthetic/25",
} as const;
export type Tone = keyof typeof TONES;

export function Badge({ tone = "neutral", children, icon, className, title }: { tone?: Tone; children: ReactNode; icon?: ReactNode; className?: string; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5 text-[11px] font-medium leading-4", TONES[tone], className)}>
      {icon}
      {children}
    </span>
  );
}

/** Real vs simulated provenance. Shape + text, never colour alone. */
export function OriginBadge({ synthetic, origin }: { synthetic: boolean; origin?: string }) {
  return synthetic ? (
    <Badge tone="synthetic" icon={<FlaskConical className="h-3 w-3" aria-hidden />} title="Simulated data generated for development and research">SIMULATED</Badge>
  ) : (
    <Badge tone="info" title="Ingested from a real source">{origin ? origin.replace("_", " ") : "REAL"}</Badge>
  );
}

const STATUS_TONE: Record<string, Tone> = {
  NEW: "info", REQUIRES_ATTENTION: "critical", UNDER_REVIEW: "warning", DISMISSED: "neutral", LINKED: "accent",
  INITIAL_TRIAGE: "info", AGENTS_RUNNING: "warning", AWAITING_REVIEW: "warning", SUMMARY_APPROVED: "accent", CLOSED: "neutral",
  ADDITIONAL_EVIDENCE_REQUESTED: "warning", CONCLUSION_REJECTED: "critical", SAMPLING_REQUESTED: "info", AGENT_RUN_FAILED: "critical",
  SUPPORTED: "accent", CONTRADICTED: "critical", UNRESOLVED: "warning", HUMAN_REVIEW: "info", PROPOSED: "neutral",
  VERIFIED: "accent", PARTIALLY_SUPPORTED: "warning", INSUFFICIENT_EVIDENCE: "neutral", REQUIRES_HUMAN_REVIEW: "info", UNSUPPORTED: "critical", REJECTED_OVERCLAIM: "critical",
  SUCCEEDED: "accent", FAILED: "critical", RUNNING: "warning", SKIPPED_NOT_DUE: "neutral", ROLLED_BACK: "neutral", PREVIEW: "neutral",
  PASSED: "accent", REVIEW_REQUIRED: "warning", PENDING_APPROVAL: "warning", APPROVED: "accent", REJECTED: "critical", DRAFT: "neutral",
  CONFIGURED: "accent", UNCONFIGURED: "neutral", DISABLED: "neutral", ERROR: "critical", READ: "neutral",
  SUPPORTING: "accent", CONTRADICTING: "critical", CONTEXTUAL: "neutral",
};
export function StatusBadge({ status }: { status: string | null | undefined }) {
  if (!status) return <span className="text-muted">—</span>;
  return <Badge tone={STATUS_TONE[status] ?? "neutral"}>{status.replace(/_/g, " ")}</Badge>;
}

export function QualityBadge({ level }: { level: string | null | undefined }) {
  if (!level) return <span className="text-muted">—</span>;
  const tone: Tone = level === "low" ? "accent" : level === "medium" ? "warning" : "critical";
  const label = level === "low" ? "Good" : level === "medium" ? "Fair" : "Poor";
  return <Badge tone={tone} title={`Data-quality concern: ${level}`}>{label}</Badge>;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("skeleton rounded", className)} aria-hidden />;
}

export function LoadingRows({ rows = 5 }: { rows?: number }) {
  return (
    <div className="space-y-2" role="status" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => <Skeleton key={i} className="h-8 w-full" />)}
    </div>
  );
}

export function EmptyState({ title, body, action }: { title: string; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-10 text-center">
      <Inbox className="h-6 w-6 text-muted" aria-hidden />
      <p className="text-sm font-medium text-ink">{title}</p>
      {body && <p className="max-w-md text-xs text-muted">{body}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof Error ? error.message : "Something went wrong";
  return (
    <div role="alert" className="flex items-center justify-between gap-3 rounded-md border border-critical/25 bg-critical-soft px-3 py-2.5 text-sm text-critical">
      <span className="flex items-center gap-2"><AlertTriangle className="h-4 w-4" aria-hidden />{msg}</span>
      {retry && <Button size="sm" variant="ghost" onClick={retry}><RefreshCw className="h-3.5 w-3.5" />Retry</Button>}
    </div>
  );
}

export function PageHeader({ title, description, actions, eyebrow }: { title: string; description?: ReactNode; actions?: ReactNode; eyebrow?: string }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        {eyebrow && <p className="mb-1 text-xs font-medium text-accent">{eyebrow}</p>}
        <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block text-xs">
      <span className="mb-1 block font-medium text-ink">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-muted">{hint}</span>}
    </label>
  );
}

export const inputCls = "h-9 w-full rounded-md border border-line bg-surface px-2.5 text-sm text-ink placeholder:text-muted/70 focus:border-secondary focus:outline-none";

/** Drop base width/height classes when the caller sets its own, since later classes do not override earlier ones in Tailwind. */
function withOverrides(base: string, extra?: string): string {
  if (!extra) return base;
  const has = (p: string) => extra.split(/\s+/).some((c) => c.startsWith(p));
  return base.split(" ").filter((c) => !((c.startsWith("w-") && has("w-")) || (c.startsWith("h-") && has("h-")))).join(" ");
}

export function Select({ value, onChange, options, label, className }: {
  value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; label: string; className?: string;
}) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} className={cx(withOverrides(inputCls, className), "pr-7", className)}>
      {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="flex items-center justify-between pt-3 text-xs text-muted">
      <span className="num">{total.toLocaleString()} result{total === 1 ? "" : "s"}</span>
      <div className="flex items-center gap-2">
        <Button size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
        <span className="num">Page {page} of {pages}</span>
        <Button size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</Button>
      </div>
    </div>
  );
}

function CountUp({ value }: { value: number }) {
  const v = useCountUp(value);
  return <>{Number.isInteger(value) ? Math.round(v).toLocaleString() : v.toFixed(1)}</>;
}

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "warning" | "critical" }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-4 py-3 transition-shadow hover:shadow-[0_2px_10px_rgb(23_37_45/0.06)]">
      <p className="text-xs font-medium text-muted">{label}</p>
      <p className={cx("num mt-1 text-2xl font-semibold", tone === "critical" ? "text-critical" : tone === "warning" ? "text-[#8a5a12]" : "text-ink")}>{typeof value === "number" ? <CountUp value={value} /> : value}</p>
      {sub && <p className="mt-0.5 text-xs text-muted">{sub}</p>}
    </div>
  );
}

export function Table({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cx("overflow-x-auto", className)}>
      <table className="w-full border-collapse text-left text-sm">{children}</table>
    </div>
  );
}
export const th = "border-b border-line px-3 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted whitespace-nowrap";
export const td = "border-b border-line/70 px-3 py-2 align-top";
