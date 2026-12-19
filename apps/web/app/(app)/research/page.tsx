"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, Loader2, Play } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge, Button, Card, EmptyState, ErrorState, Field, inputCls, LoadingRows, PageHeader, Select, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, titleCase } from "@/lib/format";
import { useChartAnimation } from "@/lib/motion";

type Exp = { id: string; code: string; name: string; experiment_type: string; config_hash: string; benchmark_version: string; status: string; created_at: string;
  finished_at: string | null; error_message: string | null; n_results: number; config?: Record<string, unknown>;
  results?: { model: string; split: string; metrics: Record<string, number | null | string>; confusion: Record<string, number>; extra: { reliability_diagram?: { bin: string; confidence: number; accuracy: number; n: number }[]; threshold?: unknown; note?: string; llm_mode?: string } }[] };
type Model = { id: string; name: string; version: string; model_type: string; status: string; evaluations: number; description: string };

const KEY_METRICS: Record<string, string[]> = {
  detection: ["precision", "recall", "f1", "pr_auc", "mean_lead_time_weeks", "event_recall", "false_alerts_per_100_site_weeks", "brier", "ece"],
  architecture: ["precision", "recall", "f1", "unsupported_conclusion_rate", "evidence_citation_precision", "contradiction_detection_rate", "task_completion_rate", "mean_execution_seconds", "llm_calls_per_investigation", "signals_evaluated"],
  sampling: ["expected_information_gain", "uncertainty_reduction_vs_random", "coverage_improvement", "sampling_cost", "instances"],
  forecasting: ["mae", "rmse", "interval_coverage_80", "n"],
};
const QUESTIONS = [
  "Does combining multiple streams improve detection? (compare bayesian_multisource vs robust_z)",
  "Does agent-based investigation reduce unsupported conclusions? (architecture A vs C)",
  "Does independent verification improve evidence accuracy? (C vs D)",
  "Does adaptive sampling reduce uncertainty more than random selection?",
  "Does detection generalise to held-out districts? (geographic_holdout split)",
  "Does the multi-agent architecture justify its cost? (execution time, LLM calls)",
  "Is the system robust when a source is unavailable? (D vs D_no_clinical)",
];

export default function ResearchPage() {
  const { can } = useAuth();
  const anim = useChartAnimation();
  const toast = useToast();
  const qc = useQueryClient();
  const [type, setType] = useState("detection");
  const [name, setName] = useState("");
  const [cfgText, setCfgText] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [splitSel, setSplitSel] = useState("");
  const [cmModel, setCmModel] = useState("");
  const bench = useQuery({ queryKey: ["bench"], queryFn: () => api<{ version: string; categories: string[]; defaults: Record<string, Record<string, unknown>>; notes: string[] }>("/research/benchmarks") });
  const exps = useQuery({ queryKey: ["experiments"], queryFn: () => api<Paged<Exp>>("/research/experiments", { query: { page_size: 50 } }),
    refetchInterval: (q) => (q.state.data?.items.some((e) => e.status === "RUNNING" || e.status === "PENDING") ? 3000 : false) });
  const models = useQuery({ queryKey: ["models"], queryFn: () => api<Model[]>("/research/models") });
  const detail = useQuery({ queryKey: ["experiment", open], enabled: !!open, queryFn: () => api<Exp>(`/research/experiments/${open}`),
    refetchInterval: (q) => (q.state.data && ["RUNNING", "PENDING"].includes(q.state.data.status) ? 3000 : false) });
  useEffect(() => { if (bench.data) setCfgText(JSON.stringify(bench.data.defaults[type] ?? {}, null, 2)); }, [type, bench.data]);
  useEffect(() => { if (!open && exps.data?.items[0]) setOpen(exps.data.items[0].code); }, [exps.data, open]);
  const create = useMutation({
    mutationFn: () => api<{ experiment: Exp }>("/research/experiments", { body: { experiment_type: type, name: name || `${titleCase(type)} experiment`, config: JSON.parse(cfgText || "{}") } }),
    onSuccess: (r) => { toast(`Experiment ${r.experiment.code} ${r.experiment.status === "PENDING" ? "queued" : "finished"}`); setOpen(r.experiment.code); qc.invalidateQueries({ queryKey: ["experiments"] }); qc.invalidateQueries({ queryKey: ["models"] }); },
    onError: (e) => toast((e as Error).message, "error"),
  });
  const e = detail.data;
  const splits = useMemo(() => Array.from(new Set((e?.results ?? []).map((r) => r.split))), [e]);
  const split = splitSel && splits.includes(splitSel) ? splitSel : splits[0];
  const rows = (e?.results ?? []).filter((r) => r.split === split);
  const metrics = KEY_METRICS[e?.experiment_type ?? "detection"] ?? [];
  const chartMetrics = e?.experiment_type === "detection" ? ["f1", "pr_auc"] : e?.experiment_type === "architecture" ? ["f1", "unsupported_conclusion_rate"] : e?.experiment_type === "sampling" ? ["expected_information_gain"] : ["mae", "rmse"];
  const cm = rows.find((r) => r.model === (cmModel || rows[0]?.model));

  return (
    <>
      <PageHeader eyebrow="Model and research laboratory" title="Research lab"
        description="Reproducible experiments on a versioned synthetic benchmark. Each experiment stores its configuration hash; models are registered but never promoted to production without an explicit, audited decision." />
      <div className="grid gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title="New experiment" subtitle={`Benchmark ${bench.data?.version ?? "…"}`}>
            {can("research:run") ? (
              <div className="space-y-3">
                <Field label="Experiment type"><Select label="Type" value={type} onChange={setType} options={[
                  { value: "detection", label: "Detection model comparison" }, { value: "architecture", label: "Architecture comparison (A–D)" },
                  { value: "sampling", label: "Adaptive sampling vs random" }, { value: "forecasting", label: "Forecasting baselines" }]} /></Field>
                <Field label="Name"><input className={inputCls} value={name} placeholder={`${titleCase(type)} experiment`} onChange={(ev) => setName(ev.target.value)} /></Field>
                <Field label="Configuration (JSON)" hint="Splits, hold-out districts, seeds and categories. Identical configuration gives an identical hash."><textarea aria-label="Experiment configuration" className={`${inputCls} h-48 py-2 font-mono text-[11px]`} value={cfgText} onChange={(ev) => setCfgText(ev.target.value)} /></Field>
                <Button variant="primary" className="w-full" onClick={() => create.mutate()} loading={create.isPending}><Play className="h-3.5 w-3.5" />Run experiment</Button>
                <p className="text-[11px] text-muted">Architecture experiments create temporary sandbox workspaces and can take a few minutes.</p>
              </div>
            ) : <p className="text-sm text-muted">Your role can view experiments but not run them.</p>}
          </Card>
          <Card title="Experiment history" bodyClassName="p-0">
            {exps.isLoading ? <div className="p-4"><LoadingRows /></div> : !exps.data?.items.length ? <EmptyState title="No experiments yet" /> : (
              <ul className="divide-y divide-line">{exps.data.items.map((x) => (
                <li key={x.id}><button onClick={() => setOpen(x.code)} className={`w-full px-4 py-2.5 text-left hover:bg-canvas ${open === x.code ? "bg-canvas" : ""}`}>
                  <div className="flex items-center justify-between gap-2"><span className="text-sm font-medium">{x.code}</span><StatusBadge status={x.status} /></div>
                  <p className="truncate text-xs text-muted">{x.name} · {x.experiment_type}</p>
                  <p className="font-mono text-[10px] text-muted">{x.config_hash.slice(0, 16)} · {fmtDate(x.created_at, true)}</p>
                </button></li>))}</ul>
            )}
          </Card>
          <Card title="Research questions">
            <ol className="list-decimal space-y-1 pl-4 text-xs text-muted">{QUESTIONS.map((q) => <li key={q}>{q}</li>)}</ol>
          </Card>
        </div>
        <div className="space-y-4">
          {!e ? <Card><EmptyState title="Select or run an experiment" /></Card> : (
            <Card title={<span className="flex items-center gap-2"><FlaskConical className="h-4 w-4 text-synthetic" />{e.code} · {e.name}</span>}
              subtitle={`${titleCase(e.experiment_type)} · benchmark ${e.benchmark_version} · config ${e.config_hash.slice(0, 20)}… · ${e.finished_at ? `finished ${fmtDate(e.finished_at, true)}` : "not finished"}`}
              actions={<StatusBadge status={e.status} />}>
              {["RUNNING", "PENDING"].includes(e.status) && <p className="flex items-center gap-2 text-sm text-muted"><Loader2 className="h-4 w-4 animate-spin" />Running…</p>}
              {e.error_message && <ErrorState error={new Error(e.error_message)} />}
              {!!e.results?.length && (<>
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  {splits.map((s) => <Button key={s} size="sm" variant={s === split ? "primary" : "secondary"} onClick={() => setSplitSel(s)}>{titleCase(s)}</Button>)}
                  <Badge tone="synthetic">Synthetic benchmark</Badge>
                  {rows[0]?.extra?.llm_mode && <Badge>{rows[0].extra.llm_mode}</Badge>}
                </div>
                <div style={{ height: 240 }} role="img" aria-label={`Bar chart comparing ${chartMetrics.join(" and ")} across models for split ${split}`}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={rows.map((r) => ({ model: r.model.replace("architecture_", ""), ...Object.fromEntries(chartMetrics.map((m) => [m, typeof r.metrics[m] === "number" ? r.metrics[m] : 0])) }))} margin={{ left: 0, right: 10 }}>
                      <CartesianGrid stroke="#E3E9EC" vertical={false} /><XAxis dataKey="model" tick={{ fontSize: 10, fill: "#667781" }} interval={0} angle={-15} textAnchor="end" height={50} />
                      <YAxis tick={{ fontSize: 11, fill: "#667781" }} /><Tooltip contentStyle={{ fontSize: 12 }} /><Legend wrapperStyle={{ fontSize: 11 }} />
                      {chartMetrics.map((m, i) => <Bar key={m} dataKey={m} fill={["#176B68", "#3575A3", "#D99B37"][i]} {...anim} />)}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <Table className="mt-3">
                  <thead><tr><th className={th}>Model</th>{metrics.map((m) => <th key={m} className={th}>{m.replace(/_/g, " ")}</th>)}</tr></thead>
                  <tbody>{rows.map((r) => (
                    <tr key={r.model} className="hover:bg-canvas"><td className={`${td} font-mono text-xs`}>{r.model}</td>
                      {metrics.map((m) => <td key={m} className={`${td} num text-xs`}>{r.metrics[m] === null || r.metrics[m] === undefined ? "—" : String(r.metrics[m])}</td>)}</tr>))}
                  </tbody>
                </Table>
                {e.experiment_type !== "sampling" && e.experiment_type !== "forecasting" && cm && (
                  <div className="mt-4 grid gap-4 md:grid-cols-2">
                    <div>
                      <div className="mb-2 flex items-center gap-2"><p className="text-xs font-semibold">Confusion matrix</p>
                        <Select label="Model for confusion matrix" className="h-8 w-52 text-xs" value={cmModel || rows[0].model} onChange={setCmModel} options={rows.map((r) => ({ value: r.model, label: r.model }))} /></div>
                      <table className="text-center text-xs" aria-label="Confusion matrix">
                        <thead><tr><th /><th className="px-3 py-1 text-muted">Predicted +</th><th className="px-3 py-1 text-muted">Predicted −</th></tr></thead>
                        <tbody>
                          <tr><th className="pr-2 text-right text-muted">Actual +</th><td className="num border border-line bg-accent-soft px-4 py-3 font-semibold">{cm.confusion.tp}</td><td className="num border border-line px-4 py-3">{cm.confusion.fn}</td></tr>
                          <tr><th className="pr-2 text-right text-muted">Actual −</th><td className="num border border-line bg-critical-soft px-4 py-3">{cm.confusion.fp}</td><td className="num border border-line px-4 py-3">{cm.confusion.tn}</td></tr>
                        </tbody>
                      </table>
                    </div>
                    {cm.extra?.reliability_diagram && cm.extra.reliability_diagram.length > 0 && (
                      <div>
                        <p className="mb-2 text-xs font-semibold">Reliability diagram (Platt-calibrated on training split)</p>
                        <div style={{ height: 180 }} role="img" aria-label="Reliability diagram: predicted probability versus observed frequency">
                          <ResponsiveContainer width="100%" height="100%">
                            <LineChart data={cm.extra.reliability_diagram}><CartesianGrid stroke="#E3E9EC" /><XAxis dataKey="confidence" type="number" domain={[0, 1]} tick={{ fontSize: 10 }} />
                              <YAxis domain={[0, 1]} tick={{ fontSize: 10 }} /><Tooltip contentStyle={{ fontSize: 12 }} />
                              <Line dataKey="accuracy" stroke="#176B68" dot {...anim} /><Line data={[{ confidence: 0, accuracy: 0 }, { confidence: 1, accuracy: 1 }]} dataKey="accuracy" stroke="#9AABB4" strokeDasharray="4 4" dot={false} {...anim} />
                            </LineChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    )}
                  </div>
                )}
                <details className="mt-4"><summary className="cursor-pointer text-xs text-muted">Reproducible configuration</summary><pre className="mt-2 max-h-60 overflow-auto rounded bg-canvas p-2 text-[11px]">{JSON.stringify(e.config, null, 2)}</pre></details>
              </>)}
            </Card>
          )}
          <Card title="Model registry" subtitle="Status changes require an administrator and a successful experiment that evaluated the model" bodyClassName="p-0">
            {models.isLoading ? <div className="p-4"><LoadingRows /></div> : models.error ? <div className="p-4"><ErrorState error={models.error} /></div> : (
              <Table><thead><tr>{["Model", "Type", "Version", "Status", "Evaluations"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
                <tbody>{models.data?.map((m) => <tr key={m.id}><td className={`${td} font-mono text-xs`}>{m.name}</td><td className={`${td} text-xs`}>{m.model_type}</td><td className={`${td} text-xs`}>{m.version}</td>
                  <td className={td}><Badge tone={m.status === "PRODUCTION" ? "accent" : m.status === "CANDIDATE" ? "info" : "neutral"}>{m.status}</Badge></td><td className={`${td} num text-xs`}>{m.evaluations}</td></tr>)}</tbody></Table>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}
