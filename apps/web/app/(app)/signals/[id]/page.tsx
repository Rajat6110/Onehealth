"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Microscope } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { TimeSeriesChart, type ForecastPoint, type SeriesPoint } from "@/components/charts/time-series";
import { SurveillanceMap } from "@/components/map/surveillance-map";
import { Badge, Button, Card, ErrorState, inputCls, LoadingRows, OriginBadge, PageHeader, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtNum, titleCase } from "@/lib/format";
import type { Observation, Signal, UncertaintyComponent } from "@/lib/types";

type Related = { id: string; code: string; observation_type: string; geographic_area_id: string; distance_km: number | null; lag_days: number; score: number; status: string; is_synthetic: boolean; same_pathogen: boolean };
type Detail = Signal & {
  uncertainty: Record<string, UncertaintyComponent>; model_output: { methods: Record<string, number | null>; flags: Record<string, boolean>; votes: number; min_votes: number; notes: string[]; coordinate_precision: string };
  model: { name: string; version: string; method: string; params: Record<string, unknown>; description: string }; series: SeriesPoint[]; forecast: { points?: ForecastPoint[]; method?: string };
  unit: string | null; observations: Observation[]; related_signals: Related[]; related_note: string; investigations: { id: string; code: string; status: string; title: string }[];
  suggested_investigation: { title: string; objective: string; related_streams: string[]; related_signal_count: number };
};

const UNC_LABELS: Record<string, string> = { anomaly_strength: "Anomaly strength", data_quality: "Data quality", model_uncertainty: "Model uncertainty",
  source_reliability: "Source reliability", geographic_uncertainty: "Geographic uncertainty", evidence_completeness: "Evidence completeness" };

export default function SignalDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const q = useQuery({ queryKey: ["signal", id], queryFn: () => api<Detail>(`/signals/${id}`) });
  const reviewM = useMutation({ mutationFn: (status: string) => api(`/signals/${id}/review`, { body: { status, note } }),
    onSuccess: () => { toast("Signal updated"); qc.invalidateQueries({ queryKey: ["signal", id] }); }, onError: (e) => toast((e as Error).message, "error") });
  const createInv = useMutation({ mutationFn: () => api<{ code: string }>("/investigations", { body: { signal_id: id, run_agents: can("investigations:run_agents") } }),
    onSuccess: (r) => { toast(`Investigation ${r.code} created`); router.push(`/investigations/${r.code}`); }, onError: (e) => toast((e as Error).message, "error") });
  if (q.isLoading) return <LoadingRows rows={12} />;
  if (q.error || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const s = q.data;
  const pts = [
    ...(s.latitude != null ? [{ id: "trigger", lat: s.latitude, lon: s.longitude as number, layer: "signals", label: `${s.code} (this signal)`, synthetic: s.is_synthetic, emphasis: 3 }] : []),
  ];
  return (
    <>
      <Link href="/signals" className="mb-3 inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="h-3.5 w-3.5" />Signals</Link>
      <PageHeader eyebrow={`Signal ${s.code}`} title={`${titleCase(s.observation_type)} anomaly · ${s.pathogen_name ?? "unspecified pathogen"} · ${s.geographic_area_name}`}
        description={`${s.site_name ?? ""} — window ${fmtDate(s.window_start)} to ${fmtDate(s.window_end)}. Statistical anomaly only; requires review.`}
        actions={<><OriginBadge synthetic={s.is_synthetic} /><StatusBadge status={s.status} /></>} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-4">
          <Card title="Signal summary">
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              <div><p className="text-[11px] uppercase text-muted">Observed (peak week)</p><p className="num text-lg font-semibold">{fmtNum(s.observed_value, 2)} <span className="text-xs font-normal text-muted">{s.unit}</span></p></div>
              <div><p className="text-[11px] uppercase text-muted">Seasonal expectation</p><p className="num text-lg font-semibold">{fmtNum(s.baseline_value, 2)}</p></div>
              <div><p className="text-[11px] uppercase text-muted">Robust z (adjusted)</p><p className="num text-lg font-semibold">{s.score.toFixed(2)}</p></div>
              <div><p className="text-[11px] uppercase text-muted">Persistence</p><p className="num text-lg font-semibold">{s.persistence_weeks} week(s)</p></div>
            </div>
          </Card>
          <Card title="Time series and historical baseline" subtitle={`Weekly ${s.unit ?? ""}; expectation from harmonic seasonal regression on past data only. ${s.forecast?.method ? "Forecast: exponential smoothing, 80% interval." : ""}`}>
            <TimeSeriesChart data={s.series} forecast={s.forecast?.points ?? []} unit={s.unit} highlight={[s.window_start.slice(0, 10), s.window_end.slice(0, 10)]}
              description={`Weekly ${s.observation_type} values for ${s.geographic_area_name} with seasonal expectation, expected range and flagged weeks; the signal window is highlighted.`} />
          </Card>
          <Card title="Uncertainty breakdown" subtitle="Separate components — deliberately not combined into one confidence number">
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {Object.entries(s.uncertainty).map(([k, u]) => (
                <div key={k} className="rounded-md border border-line p-3">
                  <div className="flex items-center justify-between"><p className="text-xs font-semibold">{UNC_LABELS[k] ?? k}</p><Badge tone={["low", "strong"].includes(String(u.level)) ? "accent" : u.level === "medium" || u.level === "moderate" ? "warning" : "critical"}>{String(u.level)}</Badge></div>
                  <p className="mt-1.5 text-xs leading-relaxed text-muted">{u.explanation}</p>
                  {u.value !== undefined && <p className="num mt-1 text-[11px] text-muted">value {String(u.value)}</p>}
                </div>
              ))}
            </div>
          </Card>
          <Card title="Detection method" subtitle={`${s.model.name} v${s.model.version} — ${s.model.description}`}>
            <Table>
              <thead><tr>{["Detector", "Score at peak", "Flagged"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{Object.entries(s.model_output.methods).map(([m, v]) => (
                <tr key={m}><td className={`${td} font-mono text-xs`}>{m}</td><td className={`${td} num text-xs`}>{v === null ? "n/a" : v.toFixed(2)}</td>
                  <td className={td}>{s.model_output.flags[m] ? <Badge tone="warning">yes</Badge> : <span className="text-xs text-muted">no</span>}</td></tr>))}
              </tbody>
            </Table>
            <p className="mt-2 text-xs text-muted">Ensemble rule: a week is anomalous when at least {s.model_output.min_votes} detectors agree and the value itself is elevated. Agreement at peak: {s.model_output.votes}. {s.model_output.notes?.join("; ")}</p>
          </Card>
          <Card title="Source observations" bodyClassName="p-0">
            <Table>
              <thead><tr>{["Date", "Value", "Site", "Flags", "Data"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{s.observations.map((o) => (
                <tr key={o.id} className="hover:bg-canvas"><td className={`${td} num text-xs`}><Link href={`/surveillance/${o.id}`} className="text-secondary hover:underline">{fmtDate(o.observed_at)}</Link></td>
                  <td className={`${td} num text-xs`}>{o.value === null ? "missing" : `${fmtNum(o.value, 2)} ${o.unit ?? ""}`}</td><td className={`${td} text-xs`}>{o.site_name}</td>
                  <td className={`${td} text-[11px] text-muted`}>{o.quality_flags.join(", ") || "—"}</td><td className={td}><OriginBadge synthetic={o.is_synthetic} /></td></tr>))}
              </tbody>
            </Table>
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Suggested investigation">
            <p className="text-sm font-medium">{s.suggested_investigation.title}</p>
            <p className="mt-1 text-xs leading-relaxed text-muted">{s.suggested_investigation.objective}</p>
            <p className="mt-2 text-xs text-muted">Related streams: {s.suggested_investigation.related_streams.join(", ")} · {s.suggested_investigation.related_signal_count} related signal(s)</p>
            {s.investigations.length ? (
              <div className="mt-3 space-y-1">{s.investigations.map((i) => <Link key={i.id} href={`/investigations/${i.code}`} className="flex items-center justify-between rounded border border-line px-2 py-1.5 text-sm hover:bg-canvas">{i.code}<StatusBadge status={i.status} /></Link>)}</div>
            ) : can("investigations:create") && (
              <Button variant="primary" className="mt-3 w-full" onClick={() => createInv.mutate()} loading={createInv.isPending}><Microscope className="h-4 w-4" />Create investigation{can("investigations:run_agents") ? " and run agents" : ""}</Button>
            )}
          </Card>
          <Card title="Geographic context" bodyClassName="p-2">
            <SurveillanceMap points={pts} layers={["signals"]} height={220} fitKey={s.code} />
            <p className="px-2 pt-2 text-[11px] text-muted">Coordinate precision: {s.model_output.coordinate_precision}.</p>
          </Card>
          <Card title="Related signals" subtitle={s.related_note} bodyClassName="p-0">
            {s.related_signals.length ? (
              <ul className="divide-y divide-line">{s.related_signals.map((r) => (
                <li key={r.id} className="px-4 py-2 text-sm">
                  <div className="flex items-center justify-between"><Link href={`/signals/${r.code}`} className="font-medium text-secondary hover:underline">{r.code}</Link><Badge tone={r.score >= 5 ? "critical" : "warning"}>z {r.score}</Badge></div>
                  <p className="text-[11px] text-muted">{titleCase(r.observation_type)} · {r.geographic_area_id} · {r.distance_km != null ? `${r.distance_km} km` : "same area"} · lag {r.lag_days} d{r.same_pathogen ? "" : " · different pathogen"}</p>
                </li>))}</ul>
            ) : <p className="p-4 text-sm text-muted">No co-occurring signals within 75 km and ±28 days.</p>}
          </Card>
          {can("signals:review") && (
            <Card title="Review">
              <textarea aria-label="Review note" className={`${inputCls} h-20 py-2`} placeholder="Reviewer note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" onClick={() => reviewM.mutate("UNDER_REVIEW")}>Mark under review</Button>
                <Button size="sm" onClick={() => reviewM.mutate("REQUIRES_ATTENTION")}>Needs attention</Button>
                <Button size="sm" variant="danger" onClick={() => reviewM.mutate("DISMISSED")} disabled={s.status === "LINKED"}>Dismiss</Button>
              </div>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}
