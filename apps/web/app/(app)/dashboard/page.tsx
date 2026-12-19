"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo } from "react";
import { SurveillanceMap, type MapPoint } from "@/components/map/surveillance-map";
import { Badge, Card, EmptyState, ErrorState, LoadingRows, OriginBadge, PageHeader, QualityBadge, Skeleton, Stat, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { api, type Paged } from "@/lib/api";
import { rangeBounds, useFilters } from "@/lib/filters";
import { ago, fmtDate, fmtNum, titleCase } from "@/lib/format";
import type { Signal } from "@/lib/types";

interface Summary {
  reference_date: string; latest_observation: string | null; has_synthetic_data: boolean; has_real_data: boolean;
  metrics: Record<string, { value: number; [k: string]: unknown }>;
}
type Feature = { geometry: { coordinates: [number, number] }; properties: { id: string; observation_type: string; value: number | null; unit: string | null; is_synthetic: boolean; site_name: string | null; area: string | null; observed_at: string } };

export default function Dashboard() {
  const router = useRouter();
  const { f } = useFilters();
  const base = { pathogen_id: f.pathogen || undefined, geography_id: f.area || undefined };
  const summary = useQuery({ queryKey: ["summary", f], queryFn: async () => {
    const first = await api<Summary>("/dashboard/summary", { query: base });
    if (f.range === "all") return first;
    return api<Summary>("/dashboard/summary", { query: { ...base, ...rangeBounds(f.range, first.latest_observation) } });
  } });
  const bounds = rangeBounds(f.range, summary.data?.latest_observation);
  const geo = useQuery({ queryKey: ["geo", f, bounds.date_from], enabled: !!summary.data,
    queryFn: () => api<{ features: Feature[] }>("/observations/geojson", { query: { pathogen_id: base.pathogen_id, ...bounds } }) });
  const sites = useQuery({ queryKey: ["sites-map"], queryFn: () => api<{ id: string; name: string; latitude: number; longitude: number; is_synthetic: boolean; is_candidate: boolean; site_type: string }[]>("/sites") });
  const signals = useQuery({ queryKey: ["dash-signals", f], queryFn: () => api<Paged<Signal>>("/signals", { query: { ...base, page_size: 12, status: "NEW,REQUIRES_ATTENTION,UNDER_REVIEW,LINKED", sort: "score" } }) });
  const invs = useQuery({ queryKey: ["dash-invs"], queryFn: () => api<Paged<{ code: string; title: string; status: string; is_synthetic: boolean; geographic_area_id: string }>>("/investigations", { query: { page_size: 50, status: "INITIAL_TRIAGE,AGENTS_RUNNING,AWAITING_REVIEW,SUMMARY_APPROVED,ADDITIONAL_EVIDENCE_REQUESTED,SAMPLING_REQUESTED" } }) });
  const activity = useQuery({ queryKey: ["activity"], queryFn: () => api<{ at: string; kind: string; status: string; title: string; entity_id: string }[]>("/dashboard/activity", { query: { limit: 25 } }), refetchInterval: 30_000 });

  const points = useMemo<MapPoint[]>(() => {
    const pts: MapPoint[] = (geo.data?.features ?? []).map((ft) => ({
      id: `obs:${ft.properties.id}`, lat: ft.geometry.coordinates[1], lon: ft.geometry.coordinates[0], layer: ft.properties.observation_type,
      label: ft.properties.site_name ?? ft.properties.area ?? "Observation", synthetic: ft.properties.is_synthetic,
      value: `${fmtNum(ft.properties.value)} ${ft.properties.unit ?? ""} · ${fmtDate(ft.properties.observed_at)}`, extra: { obsId: ft.properties.id },
    }));
    for (const s of sites.data ?? []) if (s.latitude != null && !s.is_candidate)
      pts.push({ id: `site:${s.id}`, lat: s.latitude, lon: s.longitude, layer: "sites", label: s.name, synthetic: s.is_synthetic, value: titleCase(s.site_type) });
    for (const s of signals.data?.items ?? []) if (s.latitude != null && s.longitude != null)
      pts.push({ id: `sig:${s.code}`, lat: s.latitude + 0.012, lon: s.longitude + 0.012, layer: "signals", label: `${s.code} · ${s.observation_type}`, synthetic: s.is_synthetic, value: `z ${s.score.toFixed(1)}`, emphasis: Math.min(3, s.score / 4), extra: { code: s.code } });
    return pts;
  }, [geo.data, sites.data, signals.data]);

  const m = summary.data?.metrics;
  const empty = m && m.observations_ingested.value === 0;
  return (
    <>
      <PageHeader eyebrow="Intelligence dashboard" title="Surveillance overview"
        description={summary.data?.latest_observation ? `Latest observation ${fmtDate(summary.data.latest_observation)}. Counts reflect the filters above.` : "Live counts from the platform database."}
        actions={summary.data?.has_synthetic_data && <OriginBadge synthetic />} />
      {summary.error && <ErrorState error={summary.error} retry={() => summary.refetch()} />}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {!m ? Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-[84px]" />) : (<>
          <Stat label="Sites reporting" value={Number(m.sites_reporting.value)} sub={`of ${m.sites_reporting.of} active sites · last 14 days`} />
          <Stat label="Observations" value={Number(m.observations_ingested.value)} sub={m.observations_ingested.synthetic ? `${fmtNum(m.observations_ingested.synthetic as number)} simulated` : "all from real sources"} />
          <Stat label="Signals to review" value={m.signals_requiring_review.value} tone={(m.signals_requiring_review.requires_attention as number) > 0 ? "critical" : undefined} sub={`${m.signals_requiring_review.requires_attention} need attention`} />
          <Stat label="Active investigations" value={m.active_investigations.value} sub={`${m.active_investigations.awaiting_review} awaiting review`} />
          <Stat label="Sampling plans pending" value={m.pending_sampling_recommendations.value} sub="awaiting approval" tone={m.pending_sampling_recommendations.value ? "warning" : undefined} />
          <Stat label="Data-quality warnings" value={m.data_quality_warnings.value} sub={`${m.data_quality_warnings.failed_sources} source(s) with errors`} tone={m.data_quality_warnings.value ? "warning" : undefined} />
        </>)}
      </div>

      {empty ? (
        <Card className="mt-4"><EmptyState title="No observations yet" body="Load the synthetic demonstration dataset, upload aggregated data or connect the CDC wastewater source to begin."
          action={<Link className="text-sm font-medium text-accent hover:underline" href="/data-sources">Go to the data observatory →</Link>} /></Card>
      ) : (
        <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
          <Card title="Geographic surveillance" subtitle="Latest observation per site and stream. Click a point for details." bodyClassName="p-2">
            <SurveillanceMap points={points} height={500} fitKey={`${f.area}${f.pathogen}`}
              layers={["wastewater", "clinical", "animal", "environmental", "genomic", "signals", "sites"]} defaultHidden={["sites"]}
              onSelect={(p) => { if (p.extra?.code) router.push(`/signals/${p.extra.code}`); else if (p.extra?.obsId) router.push(`/surveillance/${p.extra.obsId}`); }} />
            <p className="px-2 pt-2 text-[11px] text-muted">Active investigations: {invs.data?.total ?? 0}. Records with only state-level location are drawn at the state centroid and flagged accordingly.</p>
          </Card>
          <Card title="Activity" subtitle="Ingestion, detection, agents and reviews" bodyClassName="max-h-[540px] overflow-y-auto p-0">
            {activity.isLoading ? <div className="p-4"><LoadingRows /></div> : activity.error ? <div className="p-4"><ErrorState error={activity.error} /></div> : (
              <ol className="divide-y divide-line">
                {(activity.data ?? []).map((a, i) => (
                  <li key={i} className="flex gap-3 px-4 py-2.5">
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${a.status === "FAILED" ? "bg-critical" : a.kind === "signal" ? "bg-warning" : a.kind === "agents" ? "bg-secondary" : "bg-accent"}`} aria-hidden />
                    <div className="min-w-0">
                      <p className="truncate text-sm">{a.title}</p>
                      <p className="text-[11px] text-muted">{titleCase(a.kind)} · {ago(a.at)}</p>
                    </div>
                  </li>
                ))}
                {!activity.data?.length && <li className="p-4 text-sm text-muted">No activity yet.</li>}
              </ol>
            )}
          </Card>
        </div>
      )}

      <Card className="mt-4" title="Signals overview" subtitle="Highest-scoring signals that are open or linked to an investigation" actions={<Link href="/signals" className="text-xs font-medium text-accent hover:underline">All signals →</Link>} bodyClassName="p-0">
        {signals.isLoading ? <div className="p-4"><LoadingRows /></div> : signals.error ? <div className="p-4"><ErrorState error={signals.error} /></div> : !signals.data?.items.length ? (
          <EmptyState title="No open signals" body="Run detection from the Signals page after ingesting data." />
        ) : (
          <Table>
            <thead><tr>{["Signal", "Source", "Location", "Pathogen", "Window", "vs. baseline", "Quality", "Status", "Data"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
            <tbody>
              {signals.data.items.map((s) => (
                <tr key={s.id} className="cursor-pointer hover:bg-canvas" onClick={() => router.push(`/signals/${s.code}`)}>
                  <td className={td}><Link href={`/signals/${s.code}`} className="font-medium text-secondary hover:underline">{s.code}</Link><div className="text-[11px] text-muted">{titleCase(s.observation_type)}</div></td>
                  <td className={`${td} max-w-[200px] truncate text-xs`}>{s.source_name}</td>
                  <td className={`${td} text-xs`}>{s.geographic_area_name}</td>
                  <td className={`${td} text-xs`}>{s.pathogen_name ?? "—"}</td>
                  <td className={`${td} num text-xs`}>{fmtDate(s.window_start)} – {fmtDate(s.window_end)}</td>
                  <td className={`${td} num text-xs`}>{fmtNum(s.observed_value)} vs {fmtNum(s.baseline_value)} <Badge tone={s.score >= 5 ? "critical" : "warning"}>z {s.score.toFixed(1)}</Badge></td>
                  <td className={td}><QualityBadge level={s.data_quality} /></td>
                  <td className={td}><StatusBadge status={s.status} /></td>
                  <td className={td}><OriginBadge synthetic={s.is_synthetic} /></td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}
