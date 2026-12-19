"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Play } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { SurveillanceMap, type MapPoint } from "@/components/map/surveillance-map";
import { Badge, Button, Card, EmptyState, ErrorState, Field, inputCls, LoadingRows, OriginBadge, PageHeader, Select, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, titleCase } from "@/lib/format";
import type { Site } from "@/lib/types";

type Candidate = { site_id: string; site_name: string; site_code: string; site_type: string; area: string; area_name: string; latitude: number; longitude: number; rank: number; selected: boolean;
  expected_information_gain: number; marginal_information_gain: number; current_uncertainty: number; cost: number; coverage_gain: number; existing_coverage: number; reason: string; limitations: string; approval_status: string };
type Plan = { id: string; code: string; status: string; method: string; budget: number; max_sites: number; total_cost: number; total_information_gain: number; coverage_before: number | null;
  coverage_after: number | null; created_at: string; is_synthetic: boolean; selected_count: number; investigation_id: string | null;
  candidates?: Candidate[]; diagnostics?: { alternatives: { label: string; budget: number; sites: string[]; information_gain: number; cost: number }[]; beliefs: Record<string, { p: number; entropy: number; signals: string[] }>; constraints_satisfied: boolean; assay_assumptions: Record<string, [number, number]> };
  constraints?: { unmet_required_areas: string[]; region_area_ids: string[] }; approvals?: { decision: string; note: string; reviewer: string; at: string }[] };

function Planner() {
  const sp = useSearchParams();
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [region, setRegion] = useState<string[]>([]);
  const [required, setRequired] = useState<string[]>([]);
  const [excluded, setExcluded] = useState<string[]>([]);
  const [budget, setBudget] = useState(6);
  const [maxSites, setMaxSites] = useState(3);
  const [method, setMethod] = useState("greedy");
  const [inv, setInv] = useState("");
  const [planCode, setPlanCode] = useState<string | null>(sp.get("plan"));
  const [compare, setCompare] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const coverage = useQuery({ queryKey: ["coverage"], queryFn: () => api<{ sites: Site[]; reference_date: string | null }>("/sampling/coverage") });
  const areas = useQuery({ queryKey: ["areas-sampling"], queryFn: async () => {
    const lv = await Promise.all(["district", "state", "county"].map((level) => api<{ id: string; name: string; level: string; is_synthetic: boolean }[]>("/reference/areas", { query: { level } })));
    return lv.flat();
  } });
  const invs = useQuery({ queryKey: ["inv-options"], queryFn: () => api<Paged<{ id: string; code: string; title: string; geographic_area_id: string }>>("/investigations", { query: { page_size: 100 } }) });
  const plans = useQuery({ queryKey: ["plans"], queryFn: () => api<Paged<Plan>>("/sampling/recommendations", { query: { page_size: 50 } }) });
  const plan = useQuery({ queryKey: ["plan", planCode], enabled: !!planCode, queryFn: () => api<Plan>(`/sampling/${planCode}`) });
  const other = useQuery({ queryKey: ["plan", compare], enabled: !!compare, queryFn: () => api<Plan>(`/sampling/${compare}`) });

  const siteAreas = useMemo(() => new Set((coverage.data?.sites ?? []).map((s) => s.area)), [coverage.data]);
  const areaOptions = (areas.data ?? []).filter((a) => siteAreas.has(a.id));
  useEffect(() => { if (!region.length && areaOptions.length) setRegion(areaOptions.filter((a) => a.is_synthetic).map((a) => a.id).slice(0, 6)); }, [areaOptions, region.length]);
  useEffect(() => { if (!planCode && plans.data?.items[0]) setPlanCode(plans.data.items[0].code); }, [plans.data, planCode]);

  const optimize = useMutation({
    mutationFn: () => api<Plan>("/sampling/optimize", { body: { region_area_ids: region, budget, max_sites: maxSites, method, investigation_id: inv || null, excluded_site_ids: excluded, required_area_ids: required } }),
    onSuccess: (p) => { toast(`Plan ${p.code}: ${p.selected_count} site(s) selected`); setPlanCode(p.code); qc.invalidateQueries({ queryKey: ["plans"] }); },
    onError: (e) => toast((e as Error).message, "error"),
  });
  const decide = useMutation({ mutationFn: (decision: string) => api<Plan>(`/sampling/${planCode}/decision`, { body: { decision, note } }),
    onSuccess: () => { toast("Decision recorded"); qc.invalidateQueries({ queryKey: ["plan", planCode] }); qc.invalidateQueries({ queryKey: ["plans"] }); }, onError: (e) => toast((e as Error).message, "error") });

  const selectedIds = new Set((plan.data?.candidates ?? []).filter((c) => c.selected).map((c) => c.site_id));
  const points: MapPoint[] = (coverage.data?.sites ?? []).filter((s) => s.latitude != null && (!region.length || region.includes(s.area))).map((s) => ({
    id: s.id, lat: s.latitude as number, lon: s.longitude as number, synthetic: s.is_synthetic, label: s.name,
    layer: s.is_candidate ? "candidates" : "sites", emphasis: selectedIds.has(s.id) ? 3 : 0,
    value: s.is_candidate ? `candidate · cost ${s.sampling_cost}${selectedIds.has(s.id) ? " · SELECTED" : ""}${excluded.includes(s.id) ? " · excluded" : ""}` : `${titleCase(s.site_type)} · last report ${s.days_since_last ?? "?"} d before latest`,
  }));
  const stale = (coverage.data?.sites ?? []).filter((s) => !s.is_candidate && (s.days_since_last ?? 0) > 21);

  function exportPlan(p: Plan) {
    const blob = new Blob([JSON.stringify(p, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${p.code}-${p.status.toLowerCase()}.json`;
    a.click();
  }

  return (
    <>
      <PageHeader eyebrow="Adaptive sampling" title="Sampling planner"
        description="Choose where additional samples would reduce uncertainty most. Selection is a mathematical optimisation over registered candidate sites — never generated by a language model — and stays pending until a reviewer approves it." />
      <div className="grid gap-4 xl:grid-cols-[340px_minmax(0,1fr)]">
        <Card title="Optimisation settings">
          <div className="space-y-3">
            <Field label="Associated investigation (optional)">
              <Select label="Investigation" value={inv} onChange={setInv} options={[{ value: "", label: "None" }, ...(invs.data?.items ?? []).map((i) => ({ value: i.id, label: `${i.code} — ${i.title.slice(0, 40)}` }))]} />
            </Field>
            <Field label="Region (areas with registered sites)">
              <div className="max-h-36 space-y-1 overflow-y-auto rounded-md border border-line p-2">
                {areaOptions.map((a) => (
                  <label key={a.id} className="flex items-center gap-2 text-xs">
                    <input type="checkbox" className="accent-[#176B68]" checked={region.includes(a.id)} onChange={() => setRegion((r) => r.includes(a.id) ? r.filter((x) => x !== a.id) : [...r, a.id])} />
                    <span className="flex-1">{a.name}</span>
                    <button type="button" className={`rounded px-1 text-[10px] ${required.includes(a.id) ? "bg-accent text-white" : "text-muted hover:bg-canvas"}`}
                      onClick={(e) => { e.preventDefault(); setRequired((r) => r.includes(a.id) ? r.filter((x) => x !== a.id) : [...r, a.id]); }} title="Require at least one site here">req</button>
                  </label>
                ))}
                {!areaOptions.length && <p className="text-xs text-muted">No sites registered yet.</p>}
              </div>
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Sampling budget"><input type="number" min={0.5} step={0.5} className={inputCls} value={budget} onChange={(e) => setBudget(Number(e.target.value))} /></Field>
              <Field label="Maximum sites"><input type="number" min={1} max={20} className={inputCls} value={maxSites} onChange={(e) => setMaxSites(Number(e.target.value))} /></Field>
            </div>
            <Field label="Method"><Select label="Method" value={method} onChange={setMethod} options={[{ value: "greedy", label: "Greedy information gain (exact set value)" }, { value: "ortools", label: "OR-Tools CP-SAT (separable approximation)" }]} /></Field>
            <Field label="Site availability" hint="Unavailable candidates are excluded from selection.">
              <div className="max-h-28 space-y-1 overflow-y-auto rounded-md border border-line p-2">
                {(coverage.data?.sites ?? []).filter((s) => s.is_candidate && region.includes(s.area)).map((s) => (
                  <label key={s.id} className="flex items-center gap-2 text-xs"><input type="checkbox" className="accent-[#176B68]" checked={!excluded.includes(s.id)} onChange={() => setExcluded((x) => x.includes(s.id) ? x.filter((y) => y !== s.id) : [...x, s.id])} />{s.name}<span className="num ml-auto text-muted">{s.sampling_cost}</span></label>
                ))}
              </div>
            </Field>
            {can("sampling:optimize") ? <Button variant="primary" className="w-full" onClick={() => optimize.mutate()} loading={optimize.isPending} disabled={!region.length}><Play className="h-3.5 w-3.5" />Run optimisation</Button>
              : <p className="text-xs text-muted">Your role cannot run the optimiser.</p>}
          </div>
        </Card>
        <div className="space-y-4">
          <Card title="Coverage map" subtitle={`Existing sites, candidate sites (amber) and the selected plan (haloed). Reference date ${fmtDate(coverage.data?.reference_date)}.`} bodyClassName="p-2">
            {coverage.isLoading ? <LoadingRows /> : <SurveillanceMap points={points} layers={["sites", "candidates"]} height={380} fitKey={region.join()} />}
            {stale.length > 0 && <p className="px-2 pt-2 text-[11px] text-[#8a5a12]">{stale.length} active site(s) have not reported for more than 21 days before the latest observation.</p>}
          </Card>
          {plan.data ? (
            <Card title={<span className="flex items-center gap-2">Plan {plan.data.code} <StatusBadge status={plan.data.status} /> {plan.data.is_synthetic && <OriginBadge synthetic />}</span>}
              subtitle={`${plan.data.method} · budget ${plan.data.budget} · cost ${plan.data.total_cost} · expected information gain ${plan.data.total_information_gain.toFixed(3)} nats · coverage ${((plan.data.coverage_before ?? 0) * 100).toFixed(0)}% → ${((plan.data.coverage_after ?? 0) * 100).toFixed(0)}% of areas`}
              actions={<><Button size="sm" onClick={() => exportPlan(plan.data!)}><Download className="h-3.5 w-3.5" />Export</Button></>} bodyClassName="p-0">
              <Table>
                <thead><tr>{["#", "Candidate site", "Area", "Expected gain", "Marginal gain", "Uncertainty now", "Cost", "Coverage", "Reason", "Limitations"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
                <tbody>{(plan.data.candidates ?? []).map((c) => (
                  <tr key={c.site_id} className={c.selected ? "bg-accent-soft/50" : ""}>
                    <td className={`${td} num text-xs`}>{c.rank}{c.selected && <div><Badge tone="accent">selected</Badge></div>}</td>
                    <td className={`${td} text-xs`}>{c.site_name}<div className="text-[11px] text-muted">{titleCase(c.site_type)}</div></td>
                    <td className={`${td} text-xs`}>{c.area_name}</td>
                    <td className={`${td} num text-xs`}>{c.expected_information_gain.toFixed(3)}</td>
                    <td className={`${td} num text-xs`}>{c.marginal_information_gain.toFixed(3)}</td>
                    <td className={`${td} num text-xs`}>{c.current_uncertainty.toFixed(2)} nats</td>
                    <td className={`${td} num text-xs`}>{c.cost}</td>
                    <td className={`${td} text-xs`}>{c.coverage_gain ? <Badge tone="info">fills gap</Badge> : `${c.existing_coverage} existing`}</td>
                    <td className={`${td} min-w-[280px] max-w-[360px] text-[11px] leading-snug`}>{c.reason}</td>
                    <td className={`${td} min-w-[220px] max-w-[280px] text-[11px] leading-snug text-muted`}>{c.limitations}</td>
                  </tr>))}</tbody>
              </Table>
              <div className="grid gap-4 border-t border-line p-4 md:grid-cols-2">
                <div>
                  <p className="mb-1 text-xs font-semibold">Alternative plans</p>
                  <ul className="space-y-1 text-xs">{plan.data.diagnostics?.alternatives.map((a) => <li key={a.label} className="flex justify-between gap-2"><span>{a.label.replace(/_/g, " ")} (budget {a.budget})</span><span className="num">{a.sites.length} sites · gain {a.information_gain} · cost {a.cost}</span></li>)}</ul>
                  <p className="mt-2 text-xs">{plan.data.diagnostics?.constraints_satisfied ? <Badge tone="accent">All constraints satisfied</Badge> : <Badge tone="critical">Unmet required areas: {plan.data.constraints?.unmet_required_areas.join(", ")}</Badge>}</p>
                </div>
                <div>
                  <p className="mb-1 text-xs font-semibold">Approval</p>
                  {plan.data.approvals?.map((a, i) => <p key={i} className="text-xs">{a.decision} by {a.reviewer} — {a.note || "no note"} ({fmtDate(a.at, true)})</p>)}
                  {plan.data.status === "PENDING_APPROVAL" && (can("sampling:approve") ? (<>
                    <textarea aria-label="Approval note" className={`${inputCls} mt-1 h-16 py-2`} placeholder="Note (required to reject)" value={note} onChange={(e) => setNote(e.target.value)} />
                    <div className="mt-2 flex gap-2"><Button size="sm" variant="primary" onClick={() => decide.mutate("APPROVED")}>Approve plan</Button><Button size="sm" variant="danger" onClick={() => decide.mutate("REJECTED")}>Reject</Button></div>
                  </>) : <p className="text-xs text-muted">Pending approval by an authorised reviewer.</p>)}
                </div>
              </div>
            </Card>
          ) : plan.error ? <ErrorState error={plan.error} /> : <Card><EmptyState title="No sampling plan selected" body="Configure the optimisation and run it, or pick a previous plan below." /></Card>}
          <Card title="Plan history and comparison" bodyClassName="p-0">
            {!plans.data?.items.length ? <EmptyState title="No plans yet" /> : (
              <Table>
                <thead><tr>{["Plan", "Created", "Method", "Budget", "Sites", "Gain (nats)", "Cost", "Status", ""].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
                <tbody>{plans.data.items.map((p) => (
                  <tr key={p.id} className={p.code === planCode ? "bg-canvas" : ""}>
                    <td className={td}><button className="font-medium text-secondary hover:underline" onClick={() => setPlanCode(p.code)}>{p.code}</button></td>
                    <td className={`${td} num text-xs`}>{fmtDate(p.created_at, true)}</td><td className={`${td} text-xs`}>{p.method}</td><td className={`${td} num text-xs`}>{p.budget}</td>
                    <td className={`${td} num text-xs`}>{p.selected_count}</td><td className={`${td} num text-xs`}>{p.total_information_gain.toFixed(3)}</td><td className={`${td} num text-xs`}>{p.total_cost}</td>
                    <td className={td}><StatusBadge status={p.status} /></td>
                    <td className={td}>{p.code !== planCode && <Button size="sm" variant="ghost" onClick={() => setCompare(p.code)}>Compare</Button>}</td>
                  </tr>))}</tbody>
              </Table>
            )}
            {compare && plan.data && other.data && (
              <div className="grid gap-4 border-t border-line p-4 md:grid-cols-2">
                {[plan.data, other.data].map((p) => (
                  <div key={p.code} className="rounded-md border border-line p-3">
                    <p className="text-sm font-semibold">{p.code} <span className="text-xs font-normal text-muted">({p.method}, budget {p.budget})</span></p>
                    <p className="num mt-1 text-xs">Gain {p.total_information_gain.toFixed(3)} nats · cost {p.total_cost} · coverage {((p.coverage_after ?? 0) * 100).toFixed(0)}%</p>
                    <ul className="mt-2 list-disc pl-4 text-xs">{(p.candidates ?? []).filter((c) => c.selected).map((c) => <li key={c.site_id}>{c.site_name}</li>)}</ul>
                  </div>
                ))}
                <Button size="sm" variant="ghost" onClick={() => setCompare(null)}>Close comparison</Button>
              </div>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}

export default function SamplingPage() {
  return <Suspense><Planner /></Suspense>;
}
