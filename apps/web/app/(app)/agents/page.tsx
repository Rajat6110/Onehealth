"use client";
import { useQuery } from "@tanstack/react-query";
import { Bot } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge, Card, cx, EmptyState, ErrorState, LoadingRows, PageHeader, Pagination, Select, Stat, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { Dialog } from "@/components/ui/dialog";
import { api, type Paged } from "@/lib/api";
import { fmtDate, fmtNum } from "@/lib/format";
import type { AgentRun } from "@/lib/types";

type Overview = { agents: { agent: string; label: string; runs: number; succeeded: number; failed: number; running: number; avg_ms: number | null; llm_calls: number; tokens: number }[];
  tool_usage: Record<string, number>; llm_provider: string; llm_model: string; llm_note: string | null; graph: { nodes: string[]; edges: { from: string; to: string; conditional: boolean }[] } };

// Hand-placed layout for the workflow diagram (layered top-to-bottom).
const POS: Record<string, [number, number]> = {
  START: [420, 20], coordinator: [420, 80], environmental: [100, 170], clinical: [260, 170], animal_health: [420, 170], genomic: [580, 170], geospatial: [740, 170],
  epidemiology: [420, 260], sampling: [600, 330], verification: [420, 400], follow_up: [700, 400], finalize: [420, 470], human_review: [420, 535],
};
const LABEL: Record<string, string> = { START: "Signal detected", coordinator: "Coordinator", environmental: "Environmental", clinical: "Clinical", animal_health: "Animal health",
  genomic: "Genomic", geospatial: "Geospatial", epidemiology: "Epidemiology", sampling: "Sampling (optimiser)", verification: "Verification", follow_up: "Follow-up retrieval",
  finalize: "Finalize", human_review: "Human review" };

export default function AgentsPage() {
  const [agent, setAgent] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const ov = useQuery({ queryKey: ["agents-overview"], queryFn: () => api<Overview>("/agents"), refetchInterval: 15_000 });
  const runs = useQuery({ queryKey: ["agent-runs", agent, status, page], queryFn: () => api<Paged<AgentRun>>("/agents/runs", { query: { agent: agent || undefined, status: status || undefined, page, page_size: 20 } }), refetchInterval: 15_000 });
  const detail = useQuery({ queryKey: ["run", open], enabled: !!open, queryFn: () => api<AgentRun>(`/agents/runs/${open}`) });
  const stats = ov.data?.agents ?? [];
  const totals = stats.reduce((a, s) => ({ runs: a.runs + s.runs, failed: a.failed + s.failed, running: a.running + s.running, calls: a.calls + s.llm_calls }), { runs: 0, failed: 0, running: 0, calls: 0 });
  const runsBy = Object.fromEntries(stats.map((s) => [s.agent, s]));
  return (
    <>
      <PageHeader eyebrow="Multi-agent operations" title="Agent operations center"
        description="Every agent run is recorded with its inputs, tool calls, structured output, validation result and provider. Start a run from an investigation." />
      {ov.error && <ErrorState error={ov.error} />}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Stat label="Agent runs" value={fmtNum(totals.runs)} />
        <Stat label="Running" value={totals.running} />
        <Stat label="Failed" value={totals.failed} tone={totals.failed ? "critical" : undefined} sub="isolated, never fatal" />
        <Stat label="LLM calls" value={totals.calls} sub={ov.data?.llm_provider === "offline" ? "offline mode" : ov.data?.llm_model} />
        <Stat label="LLM provider" value={<span className="text-base">{ov.data?.llm_provider ?? "…"}</span>} sub={ov.data?.llm_model} />
      </div>
      {ov.data?.llm_note && <p className="mt-3 rounded-md border border-line bg-surface px-3 py-2 text-xs text-muted">{ov.data.llm_note}</p>}
      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_420px]">
        <Card title="Investigation workflow (LangGraph)" subtitle="Dashed edges are conditional: the coordinator routes only the specialists that have data in scope.">
          <svg viewBox="0 0 840 570" className="h-auto w-full" role="img" aria-label="Agent workflow graph: coordinator routes to specialists, then epidemiology, optional sampling, verification and human review">
            <defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#9AABB4" /></marker></defs>
            {(ov.data?.graph.edges ?? []).map((e, i) => {
              const a = POS[e.from], b = POS[e.to];
              if (!a || !b) return null;
              return <line key={i} x1={a[0]} y1={a[1] + 16} x2={b[0]} y2={b[1] - 18} stroke="#9AABB4" strokeWidth="1.2" strokeDasharray={e.conditional ? "4 4" : undefined} markerEnd="url(#arr)" />;
            })}
            {(ov.data?.graph.nodes ?? []).concat(["START"]).map((n) => {
              const p = POS[n];
              if (!p) return null;
              const s = runsBy[n];
              const fail = s?.failed;
              return (
                <g key={n}>
                  <rect x={p[0] - 72} y={p[1] - 17} width="144" height="34" rx="6" fill={n === "human_review" ? "#101A21" : "#fff"} stroke={fail ? "#C95353" : n === "START" ? "#D99B37" : "#176B68"} strokeWidth="1.4" />
                  <text x={p[0]} y={p[1] - 1} textAnchor="middle" fontSize="11.5" fontWeight="600" fill={n === "human_review" ? "#fff" : "#17252D"}>{LABEL[n] ?? n}</text>
                  {s && <text x={p[0]} y={p[1] + 11} textAnchor="middle" fontSize="9.5" fill="#667781">{s.runs} runs{fail ? ` · ${fail} failed` : ""}{s.avg_ms ? ` · ${Math.round(s.avg_ms)} ms` : ""}</text>}
                </g>
              );
            })}
          </svg>
        </Card>
        <div className="space-y-4">
          <Card title="Agents" bodyClassName="p-0">
            <Table><thead><tr>{["Agent", "Runs", "Failed", "Avg time"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{stats.map((s) => <tr key={s.agent}><td className={`${td} text-sm`}><Bot className="mr-1.5 inline h-3.5 w-3.5 text-accent" />{s.label}</td><td className={`${td} num text-xs`}>{s.runs}</td>
                <td className={`${td} num text-xs ${s.failed ? "text-critical" : ""}`}>{s.failed}</td><td className={`${td} num text-xs`}>{s.avg_ms ? `${Math.round(s.avg_ms)} ms` : "—"}</td></tr>)}</tbody></Table>
          </Card>
          <Card title="Tool usage" subtitle="Controlled data-access tools invoked by agents">
            <ul className="space-y-1 text-xs">{Object.entries(ov.data?.tool_usage ?? {}).map(([t, n]) => {
              const max = Math.max(...Object.values(ov.data?.tool_usage ?? { x: 1 }));
              return <li key={t} className="flex items-center gap-2"><span className="w-40 truncate font-mono">{t}</span><span className="h-1.5 flex-1 rounded bg-line"><span className="block h-full rounded bg-secondary" style={{ width: `${(n / max) * 100}%` }} /></span><span className="num w-8 text-right">{n}</span></li>;
            })}</ul>
          </Card>
        </div>
      </div>
      <Card className="mt-4" title="Agent runs" bodyClassName="p-0" actions={<>
        <Select label="Agent" className="h-8 w-40 text-xs" value={agent} onChange={(v) => { setAgent(v); setPage(1); }} options={[{ value: "", label: "All agents" }, ...stats.map((s) => ({ value: s.agent, label: s.label }))]} />
        <Select label="Status" className="h-8 w-32 text-xs" value={status} onChange={(v) => { setStatus(v); setPage(1); }} options={[{ value: "", label: "Any status" }, { value: "SUCCEEDED", label: "Succeeded" }, { value: "FAILED", label: "Failed" }, { value: "RUNNING", label: "Running" }]} />
      </>}>
        <div className="p-3">
          {runs.isLoading ? <LoadingRows /> : runs.error ? <ErrorState error={runs.error} /> : !runs.data?.items.length ? <EmptyState title="No agent runs yet" body="Run an investigation to see agent activity here." /> : (<>
            <Table><thead><tr>{["Agent", "Investigation", "Started", "Duration", "Status", "Validation", "Tools", "Provider", "Summary"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{runs.data.items.map((r) => (
                <tr key={r.id} className="cursor-pointer hover:bg-canvas" onClick={() => setOpen(r.id)}>
                  <td className={`${td} text-sm font-medium`}>{r.agent_name}</td>
                  <td className={`${td} text-xs`}><Link onClick={(e) => e.stopPropagation()} href={`/investigations/${r.investigation_code}`} className="text-secondary hover:underline">{r.investigation_code}</Link></td>
                  <td className={`${td} num text-xs`}>{fmtDate(r.started_at, true)}</td><td className={`${td} num text-xs`}>{r.duration_ms ?? "—"} ms</td>
                  <td className={td}><StatusBadge status={r.status} /></td><td className={`${td} text-[11px]`}>{r.validation_status}</td><td className={`${td} num text-xs`}>{r.tool_call_count}</td>
                  <td className={`${td} text-xs`}>{r.provider}</td><td className={`${td} max-w-[300px] truncate text-xs text-muted`}>{r.reasoning_summary}</td>
                </tr>))}</tbody></Table>
            <Pagination page={page} pageSize={20} total={runs.data.total} onPage={setPage} />
          </>)}
        </div>
      </Card>
      <Dialog open={!!open} onClose={() => setOpen(null)} title={`Agent run ${detail.data?.agent_name ?? ""}`} wide>
        {!detail.data ? <LoadingRows /> : (
          <div className="grid gap-4 md:grid-cols-2">
            <div className="space-y-2 text-sm">
              <p><span className="text-muted">Input summary:</span> {detail.data.input_summary}</p>
              <p><span className="text-muted">Evidence available:</span> {detail.data.input_evidence_codes?.join(", ") || "none"}</p>
              <p><span className="text-muted">Reasoning summary:</span> {detail.data.reasoning_summary}</p>
              <p><span className="text-muted">Validation:</span> {detail.data.validation_status} · <span className="text-muted">Provider:</span> {detail.data.provider}{detail.data.model ? `/${detail.data.model}` : ""}</p>
              {detail.data.errors?.length ? <pre className="max-h-40 overflow-auto rounded bg-critical-soft p-2 text-[11px] text-critical">{JSON.stringify(detail.data.errors.map((e) => ({ ...e, trace: undefined })), null, 2)}</pre> : <Badge tone="accent">No validation errors</Badge>}
              <p className="text-[11px] text-muted">Private chain-of-thought is not recorded; only this summary and the auditable tool log are kept.</p>
            </div>
            <div>
              <p className="mb-1 text-[11px] font-semibold uppercase text-muted">Tool calls</p>
              <ul className="max-h-48 space-y-1 overflow-auto font-mono text-[11px]">{detail.data.tool_calls?.map((t, i) => <li key={i} className="rounded border border-line px-2 py-1"><span className={cx(t.status === "ok" ? "text-accent" : "text-critical")}>{t.tool}</span> {t.ms}ms<div className="truncate text-muted">{t.result}</div></li>)}</ul>
              <p className="mb-1 mt-3 text-[11px] font-semibold uppercase text-muted">Structured output</p>
              <pre className="max-h-60 overflow-auto rounded bg-canvas p-2 text-[11px]">{JSON.stringify(detail.data.output, null, 2)}</pre>
            </div>
          </div>
        )}
      </Dialog>
    </>
  );
}
