"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, ArrowLeft, Bot, CheckCircle2, ChevronDown, FileText, Loader2, Play, XCircle } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { SurveillanceMap, type MapPoint } from "@/components/map/surveillance-map";
import { Badge, Button, Card, cx, ErrorState, inputCls, LoadingRows, OriginBadge, PageHeader, StatusBadge } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtDate, titleCase } from "@/lib/format";
import type { AgentRun, Evidence, Hypothesis, Signal } from "@/lib/types";

type Detail = {
  id: string; code: string; title: string; objective: string; status: string; verification_status: string | null; pathogen_name: string | null;
  geographic_area_id: string | null; geographic_area_name: string | null; time_start: string | null; time_end: string | null; is_synthetic: boolean;
  triggering_signal: { code: string; observation_type: string; score: number; window_start: string; window_end: string } | null;
  geographic_context: { area_id: string; area_name: string; neighbours: { id: string; name: string; distance_km: number }[]; latitude: number | null; longitude: number | null } | null;
  summary: { headline?: string; narrative?: string | null; narrative_is_ai_generated?: boolean; narrative_provider?: string; verification_status?: string;
    verification?: { overall: string; issues: { type: string; [k: string]: unknown }[]; checked_findings: number; unsupported: number; independent_supporting_groups: number; anomaly_not_outbreak: string };
    fusion?: { posterior: number; prior: number; contributions: { dependency_group: string; used_evidence: string; ignored_as_dependent: string[]; log_lr: number }[]; note: string };
    contradictions?: { between: string[]; supporting: string; against: string }[]; missing_information?: { item: string; importance: string; agent?: string }[];
    sampling_recommendations?: { plan_code: string; rank: number; reason: string; expected_information_gain: number; cost: number; approval_status: string }[];
    planned_agents?: string[]; skipped_agents?: { agent: string; reason: string }[]; failed_agents?: string[]; routing_rationale?: string[]; disclaimer?: string;
    rejected_by_reviewer?: boolean; rejection_note?: string } | null;
  model_versions: Record<string, string> | null; history: { at: string; event: string; note?: string }[]; final_decision: string | null;
  evidence: Evidence[]; hypotheses: Hypothesis[]; agent_runs: AgentRun[];
  findings: { agent: string; finding_type: string; statement: string; evidence_codes: string[]; verification_status: string; llm_summary: string | null }[];
  sampling_plans: { code: string; status: string; total_information_gain: number; total_cost: number }[];
};

const SECTIONS = ["Overview", "Evidence", "Hypotheses", "Agent activity", "Geography", "Summary", "Review"] as const;
const AGENT_LABEL: Record<string, string> = { coordinator: "Coordinator", environmental: "Environmental", clinical: "Clinical", animal_health: "Animal health",
  genomic: "Genomic", geospatial: "Geospatial", epidemiology: "Epidemiology", sampling: "Sampling", verification: "Verification" };

export default function InvestigationDetail() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const router = useRouter();
  const [section, setSection] = useState<(typeof SECTIONS)[number]>("Overview");
  const [evFilter, setEvFilter] = useState("ALL");
  const [note, setNote] = useState("");
  const [openRun, setOpenRun] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["investigation", id], queryFn: () => api<Detail>(`/investigations/${id}`),
    refetchInterval: (query) => (query.state.data?.status === "AGENTS_RUNNING" ? 2000 : false) });
  const run = useMutation({ mutationFn: () => api(`/investigations/${id}/run`, { method: "POST" }),
    onMutate: () => toast("Agents started…"),
    onSuccess: () => { toast("Agent run finished"); qc.invalidateQueries({ queryKey: ["investigation", id] }); }, onError: (e) => toast((e as Error).message, "error") });
  const review = useMutation({ mutationFn: (action: string) => api(`/investigations/${id}/review`, { body: { action, note } }),
    onSuccess: () => { toast("Review recorded"); setNote(""); qc.invalidateQueries({ queryKey: ["investigation", id] }); }, onError: (e) => toast((e as Error).message, "error") });
  const report = useMutation({ mutationFn: () => api<{ code: string }>("/reports", { body: { report_type: "investigation", entity_id: id } }),
    onSuccess: (r) => router.push(`/reports?open=${r.code}`), onError: (e) => toast((e as Error).message, "error") });
  const scope = q.data?.geographic_context ? [q.data.geographic_context.area_id, ...q.data.geographic_context.neighbours.map((n) => n.id)] : [];
  const sigs = useQuery({ queryKey: ["inv-sigs", id, scope.join()], enabled: scope.length > 0, queryFn: () => api<Paged<Signal>>("/signals", { query: { page_size: 200 } }) });
  const sites = useQuery({ queryKey: ["sites-map"], queryFn: () => api<{ id: string; name: string; latitude: number; longitude: number; is_synthetic: boolean; is_candidate: boolean; site_type: string; geographic_area_id: string }[]>("/sites") });

  const evByCode = useMemo(() => Object.fromEntries((q.data?.evidence ?? []).map((e) => [e.code, e])), [q.data]);
  const points = useMemo<MapPoint[]>(() => {
    const pts: MapPoint[] = [];
    for (const s of sigs.data?.items ?? []) if (s.latitude != null && s.geographic_area_id && scope.includes(s.geographic_area_id))
      pts.push({ id: `sig:${s.code}`, lat: s.latitude, lon: s.longitude as number, layer: "signals", label: `${s.code} · ${s.observation_type}`, synthetic: s.is_synthetic, value: `z ${s.score.toFixed(1)}`, emphasis: s.code === q.data?.triggering_signal?.code ? 3 : 1 });
    for (const s of sites.data ?? []) if (s.latitude != null && scope.includes(s.geographic_area_id))
      pts.push({ id: `site:${s.id}`, lat: s.latitude, lon: s.longitude, layer: s.is_candidate ? "candidates" : "sites", label: s.name, synthetic: s.is_synthetic, value: titleCase(s.site_type) });
    return pts;
  }, [sigs.data, sites.data, scope, q.data]);

  if (q.isLoading) return <LoadingRows rows={12} />;
  if (q.error || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const d = q.data;
  const s = d.summary ?? {};
  const running = d.status === "AGENTS_RUNNING" || run.isPending;
  const evidence = d.evidence.filter((e) => evFilter === "ALL" || e.classification === evFilter);

  const EvChip = ({ code }: { code: string }) => (
    <button onClick={() => { setSection("Evidence"); setTimeout(() => document.getElementById(`ev-${code}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 50); }}
      className={cx("rounded border px-1 font-mono text-[10px]", evByCode[code]?.classification === "SUPPORTING" ? "border-accent/30 bg-accent-soft text-accent" : evByCode[code]?.classification === "CONTRADICTING" ? "border-critical/30 bg-critical-soft text-critical" : "border-line bg-canvas text-muted")}
      title={evByCode[code]?.claim}>{code}</button>
  );

  return (
    <>
      <Link href="/investigations" className="mb-3 inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="h-3.5 w-3.5" />Investigations</Link>
      <PageHeader eyebrow={d.code} title={d.title} description={d.objective}
        actions={<>
          <OriginBadge synthetic={d.is_synthetic} /><StatusBadge status={d.status} />
          {can("investigations:run_agents") && <Button variant="primary" onClick={() => run.mutate()} loading={running} disabled={running || ["CLOSED", "SUMMARY_APPROVED"].includes(d.status)}><Play className="h-3.5 w-3.5" />{d.agent_runs.length ? "Re-run agents" : "Run investigation"}</Button>}
          {can("reports:create") && <Button onClick={() => report.mutate()} loading={report.isPending}><FileText className="h-3.5 w-3.5" />Generate report</Button>}
        </>} />
      {running && (
        <div className="mb-4 flex items-center gap-2 rounded-md border border-warning/30 bg-warning-soft px-3 py-2 text-sm text-[#8a5a12]" role="status">
          <Loader2 className="h-4 w-4 animate-spin" />Agents are investigating. This page refreshes automatically.
        </div>
      )}
      {d.is_synthetic && <p className="mb-4 rounded-md border border-synthetic/25 bg-synthetic-soft px-3 py-2 text-xs text-synthetic">All evidence in this investigation comes from simulated data in a fictional region.</p>}
      <div className="mb-4 flex flex-wrap gap-1 border-b border-line" role="tablist">
        {SECTIONS.map((x) => (
          <button key={x} role="tab" aria-selected={section === x} onClick={() => setSection(x)} className={cx("relative -mb-px px-3 py-2 text-sm transition-colors", section === x ? "font-medium text-accent" : "text-muted hover:text-ink")}>
            {x}{x === "Evidence" && <span className="num ml-1 text-[11px]">{d.evidence.length}</span>}{x === "Hypotheses" && <span className="num ml-1 text-[11px]">{d.hypotheses.length}</span>}
            {section === x && <motion.span layoutId="inv-tab" className="absolute inset-x-1 -bottom-px h-0.5 rounded-full bg-accent" transition={{ type: "spring", stiffness: 520, damping: 42 }} />}
          </button>
        ))}
      </div>

      <AnimatePresence mode="wait">
        <motion.div key={section} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}>
          {section === "Overview" && (
            <div className="grid gap-4 lg:grid-cols-3">
              <Card title="Objective & trigger" className="lg:col-span-2">
                <p className="text-sm leading-relaxed">{d.objective}</p>
                {d.triggering_signal && <p className="mt-3 text-sm">Triggered by <Link href={`/signals/${d.triggering_signal.code}`} className="font-medium text-secondary hover:underline">{d.triggering_signal.code}</Link> — {d.triggering_signal.observation_type} anomaly, robust z {d.triggering_signal.score.toFixed(1)}, {fmtDate(d.triggering_signal.window_start)} – {fmtDate(d.triggering_signal.window_end)}.</p>}
                {s.headline && <p className="mt-3 rounded-md bg-canvas px-3 py-2 text-sm"><strong>Current assessment:</strong> {s.headline}</p>}
                <dl className="mt-4 grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
                  <div><dt className="text-[11px] uppercase text-muted">Area</dt><dd>{d.geographic_area_name ?? "—"}</dd></div>
                  <div><dt className="text-[11px] uppercase text-muted">Pathogen</dt><dd>{d.pathogen_name ?? "—"}</dd></div>
                  <div><dt className="text-[11px] uppercase text-muted">Period</dt><dd className="num">{fmtDate(d.time_start)} – {fmtDate(d.time_end)}</dd></div>
                  <div><dt className="text-[11px] uppercase text-muted">Verification</dt><dd><StatusBadge status={d.verification_status} /></dd></div>
                </dl>
              </Card>
              <Card title="Orchestration" subtitle="Coordinator routing for the latest run">
                {s.planned_agents ? (
                  <ul className="space-y-1.5 text-sm">
                    {s.routing_rationale?.map((r) => <li key={r} className="flex gap-2"><CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" />{r}</li>)}
                    {s.skipped_agents?.map((x) => <li key={x.agent} className="flex gap-2 text-muted"><XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{AGENT_LABEL[x.agent]} skipped: {x.reason}</li>)}
                    {s.failed_agents?.map((x) => <li key={x} className="flex gap-2 text-critical"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{AGENT_LABEL[x]} failed (isolated)</li>)}
                  </ul>
                ) : <p className="text-sm text-muted">Agents have not run yet.</p>}
                {d.model_versions && <p className="mt-3 border-t border-line pt-2 text-[11px] text-muted">Reproducibility: {Object.entries(d.model_versions).filter(([k]) => k !== "run_group").map(([k, v]) => `${k}=${v}`).join(" · ")}</p>}
              </Card>
            </div>
          )}

          {section === "Evidence" && (
            <>
              <div className="mb-3 flex flex-wrap gap-1">
                {["ALL", "SUPPORTING", "CONTRADICTING", "CONTEXTUAL"].map((c) => (
                  <Button key={c} size="sm" variant={evFilter === c ? "primary" : "secondary"} onClick={() => setEvFilter(c)}>{titleCase(c.toLowerCase())} <span className="num opacity-70">{c === "ALL" ? d.evidence.length : d.evidence.filter((e) => e.classification === c).length}</span></Button>
                ))}
              </div>
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {evidence.map((e) => (
                  <motion.article layout key={e.code} id={`ev-${e.code}`} className={cx("rounded-lg border bg-surface p-3", e.classification === "SUPPORTING" ? "border-l-4 border-l-accent border-line" : e.classification === "CONTRADICTING" ? "border-l-4 border-l-critical border-line" : "border-line")}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold">{e.code}</span>
                      <div className="flex gap-1"><StatusBadge status={e.classification} />{e.is_synthetic && <OriginBadge synthetic />}</div>
                    </div>
                    <p className="mt-2 text-sm leading-relaxed">{e.claim}</p>
                    <dl className="mt-2 space-y-0.5 text-[11px] text-muted">
                      <div>Source: {e.source_label}</div>
                      <div>Type: {e.evidence_type} · produced by {AGENT_LABEL[e.produced_by] ?? e.produced_by} · quality {e.quality_status}</div>
                      <div>Area: {e.geographic_area_id ?? "—"} {e.observed_at && `· ${fmtDate(e.observed_at)}`}</div>
                      {e.dependency_group && <div>Dependency group: <span className="font-mono">{e.dependency_group}</span></div>}
                      {e.observation_ids.length > 0 && <div>Records: {e.observation_ids.slice(0, 3).map((o) => <Link key={o} href={`/surveillance/${o}`} className="mr-1 font-mono text-secondary hover:underline">{o.slice(0, 8)}</Link>)}{e.observation_ids.length > 3 && `+${e.observation_ids.length - 3}`}</div>}
                      {e.source_url && <div><a href={e.source_url} target="_blank" rel="noreferrer" className="text-secondary hover:underline">Source URL</a></div>}
                    </dl>
                  </motion.article>
                ))}
              </div>
            </>
          )}

          {section === "Hypotheses" && (
            <div className="space-y-3">
              <p className="text-xs text-muted">Competing explanations assessed by the epidemiology agent. Statuses describe evidential support, never confirmation. Click an evidence code to see it.</p>
              {d.hypotheses.map((h) => (
                <Card key={h.id} title={<span className="flex items-center gap-2"><span className="font-mono text-xs text-muted">{h.code}</span>{h.title}</span>} subtitle={h.description}
                  actions={<><StatusBadge status={h.status} />{h.verification_status && <Badge>{h.verification_status.replace(/_/g, " ").toLowerCase()}</Badge>}</>}>
                  <p className="text-sm">{h.assessment}</p>
                  {h.support_score !== null && (
                    <div className="mt-2 flex items-center gap-2 text-xs text-muted"><span>Model support estimate</span>
                      <div className="h-1.5 w-40 overflow-hidden rounded bg-line"><div className="h-full bg-accent" style={{ width: `${Math.round(h.support_score * 100)}%` }} /></div>
                      <span className="num">{h.support_score.toFixed(2)}</span></div>
                  )}
                  <div className="mt-3 grid gap-3 md:grid-cols-3">
                    <div><p className="mb-1 text-[11px] font-semibold uppercase text-accent">Supporting</p><div className="flex flex-wrap gap-1">{h.supporting_evidence_codes.length ? h.supporting_evidence_codes.map((c) => <EvChip key={c} code={c} />) : <span className="text-xs text-muted">none</span>}</div></div>
                    <div><p className="mb-1 text-[11px] font-semibold uppercase text-critical">Contradicting</p><div className="flex flex-wrap gap-1">{h.contradicting_evidence_codes.length ? h.contradicting_evidence_codes.map((c) => <EvChip key={c} code={c} />) : <span className="text-xs text-muted">none</span>}</div></div>
                    <div><p className="mb-1 text-[11px] font-semibold uppercase text-muted">Missing</p><ul className="list-disc pl-4 text-xs text-muted">{h.missing_evidence.length ? h.missing_evidence.map((m) => <li key={m}>{m}</li>) : <li>nothing listed</li>}</ul></div>
                  </div>
                </Card>
              ))}
              {!d.hypotheses.length && <Card><p className="text-sm text-muted">Run the investigation to generate hypotheses.</p></Card>}
            </div>
          )}

          {section === "Agent activity" && (
            <Card title="Agent execution timeline" subtitle="Concise reasoning summaries and auditable tool activity. Private chain-of-thought is never stored or shown." bodyClassName="p-0">
              <ol className="divide-y divide-line">
                {d.agent_runs.map((r) => (
                  <li key={r.id}>
                    <button className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-canvas" onClick={() => setOpenRun(openRun === r.id ? null : r.id)} aria-expanded={openRun === r.id}>
                      <Bot className={cx("h-4 w-4", r.status === "FAILED" ? "text-critical" : "text-accent")} />
                      <span className="w-32 text-sm font-medium">{AGENT_LABEL[r.agent_name] ?? r.agent_name}</span>
                      <StatusBadge status={r.status} />
                      <span className="hidden flex-1 truncate text-xs text-muted md:block">{r.reasoning_summary}</span>
                      <span className="num text-[11px] text-muted">{r.tool_call_count} tools · {r.duration_ms ?? "—"} ms · {r.provider}</span>
                      <ChevronDown className={cx("h-4 w-4 text-muted transition", openRun === r.id && "rotate-180")} />
                    </button>
                    {openRun === r.id && <RunDetail runId={r.id} findings={d.findings.filter((f) => f.agent === r.agent_name)} EvChip={EvChip} />}
                  </li>
                ))}
                {!d.agent_runs.length && <li className="p-4 text-sm text-muted">No agent runs yet.</li>}
              </ol>
            </Card>
          )}

          {section === "Geography" && (
            <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_300px]">
              <Card title="Signals and sites in scope" subtitle="Trigger area plus neighbours within 60 km" bodyClassName="p-2">
                <SurveillanceMap points={points} layers={["signals", "sites", "candidates"]} height={440} fitKey={d.code} />
              </Card>
              <Card title="Areas considered">
                <ul className="space-y-1 text-sm">
                  <li className="font-medium">{d.geographic_context?.area_name} <Badge tone="accent">trigger</Badge></li>
                  {d.geographic_context?.neighbours.map((n) => <li key={n.id} className="flex justify-between"><span>{n.name}</span><span className="num text-xs text-muted">{n.distance_km} km</span></li>)}
                </ul>
                <p className="mt-3 text-[11px] text-muted">Spatial proximity is treated as association only and never as evidence of a causal link.</p>
              </Card>
            </div>
          )}

          {section === "Summary" && (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Investigation summary" subtitle={s.narrative_is_ai_generated ? `AI-generated draft (${s.narrative_provider}) — verify against evidence` : "Template summary assembled from structured findings (no LLM)"} className="lg:col-span-2">
                {s.rejected_by_reviewer && <p className="mb-2 rounded bg-critical-soft px-2 py-1 text-xs text-critical">Conclusion rejected by reviewer: {s.rejection_note}</p>}
                <p className="text-sm leading-relaxed">{s.narrative ?? "No narrative (generated text failed verification or agents have not run)."}</p>
                <p className="mt-3 text-xs text-muted">{s.disclaimer}</p>
              </Card>
              <Card title="Verification" subtitle={s.verification?.anomaly_not_outbreak}>
                {s.verification ? (<>
                  <p className="text-sm"><StatusBadge status={s.verification.overall} /> {s.verification.checked_findings} findings checked · {s.verification.unsupported} unsupported · {s.verification.independent_supporting_groups} independent supporting group(s)</p>
                  <ul className="mt-2 space-y-1 text-xs">{s.verification.issues.length ? s.verification.issues.map((i, k) => <li key={k} className="flex gap-1.5 text-[#8a5a12]"><AlertTriangle className="mt-0.5 h-3 w-3" />{i.type.replace(/_/g, " ")}{i.evidence ? ` (${String(i.evidence)})` : ""}</li>) : <li className="text-muted">No issues found.</li>}</ul>
                </>) : <p className="text-sm text-muted">Not verified yet.</p>}
              </Card>
              <Card title="Evidence fusion" subtitle={s.fusion?.note}>
                {s.fusion ? (<>
                  <p className="num text-sm">Prior {s.fusion.prior.toFixed(2)} → support estimate {s.fusion.posterior.toFixed(2)}</p>
                  <ul className="mt-2 space-y-1 text-xs">{s.fusion.contributions.map((c) => <li key={c.dependency_group} className="flex justify-between gap-2"><span className="font-mono">{c.dependency_group}</span><span className="num">{c.used_evidence} · log LR {c.log_lr > 0 ? "+" : ""}{c.log_lr.toFixed(2)}{c.ignored_as_dependent.length ? ` · ${c.ignored_as_dependent.length} dependent ignored` : ""}</span></li>)}</ul>
                </>) : <p className="text-sm text-muted">—</p>}
              </Card>
              <Card title="Contradictions between agents">
                {s.contradictions?.length ? <ul className="space-y-2 text-xs">{s.contradictions.map((c, i) => <li key={i}><span className="font-medium">{c.between.map((a) => AGENT_LABEL[a]).join(" vs ")}:</span> “{c.supporting.slice(0, 110)}” vs “{c.against.slice(0, 110)}”</li>)}</ul> : <p className="text-sm text-muted">None identified.</p>}
              </Card>
              <Card title="Missing information">
                {s.missing_information?.length ? <ul className="space-y-1 text-sm">{s.missing_information.map((m) => <li key={m.item} className="flex justify-between gap-2"><span>{m.item}</span><Badge tone={m.importance === "high" ? "critical" : m.importance === "medium" ? "warning" : "neutral"}>{m.importance}</Badge></li>)}</ul> : <p className="text-sm text-muted">None listed.</p>}
              </Card>
              <Card title="Sampling recommendations" className="lg:col-span-2" actions={d.sampling_plans[0] && <Link href={`/sampling?plan=${d.sampling_plans[0].code}`} className="text-xs font-medium text-accent hover:underline">Open in planner →</Link>}>
                {s.sampling_recommendations?.length ? <ul className="space-y-1.5 text-sm">{s.sampling_recommendations.map((r) => <li key={r.rank}><span className="font-medium">#{r.rank}</span> {r.reason} <StatusBadge status={r.approval_status} /></li>)}</ul> : <p className="text-sm text-muted">No sampling plan for this investigation.</p>}
              </Card>
            </div>
          )}

          {section === "Review" && (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Human review" subtitle="Qualified reviewers decide what happens next. Rejecting, closing or requesting evidence requires a note.">
                {can("investigations:review") ? (<>
                  <textarea aria-label="Reviewer note" className={`${inputCls} h-24 py-2`} placeholder="Reviewer note" value={note} onChange={(e) => setNote(e.target.value)} />
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Button variant="primary" size="sm" onClick={() => review.mutate("approve_summary")} loading={review.isPending}>Approve summary</Button>
                    <Button size="sm" onClick={() => review.mutate("request_evidence")}>Request additional evidence</Button>
                    <Button size="sm" onClick={() => review.mutate("request_sampling")}>Request further sampling</Button>
                    <Button size="sm" variant="danger" onClick={() => review.mutate("reject_conclusion")}>Reject unsupported conclusion</Button>
                    <Button size="sm" onClick={() => review.mutate("close")}>Close investigation</Button>
                  </div>
                </>) : <p className="text-sm text-muted">Your role cannot review investigations. A reviewer or administrator must act.</p>}
                {d.final_decision && <p className="mt-3 text-sm">Final decision: <strong>{d.final_decision}</strong></p>}
              </Card>
              <Card title="Investigation history">
                <ol className="space-y-2 text-sm">{[...d.history].reverse().map((h, i) => (
                  <li key={i} className="flex gap-2"><span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" /><div><p>{h.event.replace("review:", "Review: ").replace(/_/g, " ")}{h.note ? ` — “${h.note}”` : ""}</p><p className="text-[11px] text-muted">{ago(h.at)}</p></div></li>))}
                </ol>
              </Card>
            </div>
          )}
        </motion.div>
      </AnimatePresence>
    </>
  );
}

function RunDetail({ runId, findings, EvChip }: { runId: string; findings: Detail["findings"]; EvChip: (p: { code: string }) => React.ReactNode }) {
  const q = useQuery({ queryKey: ["run", runId], queryFn: () => api<AgentRun>(`/agents/runs/${runId}`) });
  if (q.isLoading) return <div className="px-4 pb-4"><LoadingRows rows={3} /></div>;
  if (!q.data) return null;
  const r = q.data;
  return (
    <div className="grid gap-4 bg-canvas/60 px-4 pb-4 pt-2 lg:grid-cols-2">
      <div>
        <p className="mb-1 text-[11px] font-semibold uppercase text-muted">Findings</p>
        <ul className="space-y-1.5 text-sm">{findings.map((f, i) => (
          <li key={i} className="rounded border border-line bg-surface p-2">
            <div className="flex items-center justify-between gap-2"><Badge>{f.finding_type}</Badge><StatusBadge status={f.verification_status} /></div>
            <p className="mt-1">{f.statement}</p>
            <div className="mt-1 flex flex-wrap gap-1">{f.evidence_codes.map((c) => <EvChip key={c} code={c} />)}</div>
          </li>))}
          {!findings.length && <li className="text-xs text-muted">No findings reported.</li>}
        </ul>
        {r.errors && r.errors.length > 0 && <pre className="mt-2 max-h-40 overflow-auto rounded bg-critical-soft p-2 text-[11px] text-critical">{JSON.stringify(r.errors.map((e) => ({ ...e, trace: undefined })), null, 2)}</pre>}
      </div>
      <div>
        <p className="mb-1 text-[11px] font-semibold uppercase text-muted">Tool calls ({r.tool_calls?.length ?? 0}) · validation {r.validation_status} · {r.provider}{r.model ? `/${r.model}` : ""}</p>
        <ul className="max-h-72 space-y-1 overflow-auto font-mono text-[11px]">{(r.tool_calls ?? []).map((t, i) => (
          <li key={i} className="rounded border border-line bg-surface px-2 py-1"><span className={t.status === "ok" ? "text-accent" : "text-critical"}>{t.tool}</span> <span className="text-muted">{t.ms}ms</span><div className="truncate text-muted">{t.result}</div></li>))}
        </ul>
        <p className="mt-2 text-[11px] text-muted">Input: {r.input_summary} · evidence available at start: {r.input_evidence_codes?.length ?? 0}</p>
      </div>
    </div>
  );
}
