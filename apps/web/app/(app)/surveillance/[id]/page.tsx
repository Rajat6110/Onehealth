"use client";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Badge, Card, ErrorState, LoadingRows, OriginBadge, PageHeader, StatusBadge } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { fmtDate, fmtNum, titleCase } from "@/lib/format";
import type { Observation } from "@/lib/types";

type Detail = Observation & { raw_source_record: Record<string, unknown>; related_same_series: Observation[]; related_nearby: Observation[]; related_note: string;
  investigations: { id: string; code: string; title: string; status: string }[] };

function KV({ k, v }: { k: string; v: React.ReactNode }) {
  return (<div className="grid grid-cols-[150px_minmax(0,1fr)] gap-2 border-b border-line/60 py-1.5 text-sm last:border-0"><dt className="text-muted">{k}</dt><dd className="min-w-0 break-words">{v ?? "—"}</dd></div>);
}

function MiniList({ items }: { items: Observation[] }) {
  if (!items.length) return <p className="text-sm text-muted">None found.</p>;
  return (
    <ul className="divide-y divide-line">
      {items.map((o) => (
        <li key={o.id} className="flex items-center justify-between gap-2 py-1.5 text-sm">
          <Link href={`/surveillance/${o.id}`} className="truncate text-secondary hover:underline">{titleCase(o.observation_type)} · {o.site_name ?? o.geographic_area_name}</Link>
          <span className="num shrink-0 text-xs text-muted">{fmtDate(o.observed_at)} · {o.value === null ? "missing" : fmtNum(o.value, 2)}</span>
        </li>
      ))}
    </ul>
  );
}

export default function ObservationDetail() {
  const { id } = useParams<{ id: string }>();
  const q = useQuery({ queryKey: ["obs", id], queryFn: () => api<Detail>(`/observations/${id}`) });
  if (q.isLoading) return <LoadingRows rows={10} />;
  if (q.error || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const o = q.data;
  return (
    <>
      <Link href="/surveillance" className="mb-3 inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="h-3.5 w-3.5" />Observations</Link>
      <PageHeader eyebrow={titleCase(o.observation_type)} title={`${o.pathogen_name ?? "Observation"} · ${o.geographic_area_name ?? "unknown area"}`}
        description={`Observed ${fmtDate(o.observed_at)}${o.site_name ? ` at ${o.site_name}` : ""}.`} actions={<OriginBadge synthetic={o.is_synthetic} origin={o.data_origin} />} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Measurement">
          <dl>
            <KV k="Value" v={o.value === null ? <Badge tone="warning">Missing (not zero)</Badge> : <span className="num font-medium">{fmtNum(o.value, 3)} {o.unit}</span>} />
            <KV k="Population denominator" v={fmtNum(o.population_denominator)} />
            {Object.entries(o.detail).map(([k, v]) => <KV key={k} k={titleCase(k)} v={Array.isArray(v) ? v.join(", ") || "—" : String(v ?? "—")} />)}
            <KV k="Quality flags" v={o.quality_flags.length ? <div className="flex flex-wrap gap-1">{o.quality_flags.map((f) => <Badge key={f} tone="warning">{f}</Badge>)}</div> : "None"} />
          </dl>
        </Card>
        <Card title="Provenance">
          <dl>
            <KV k="Source" v={o.source_name} />
            <KV k="Source record ID" v={<span className="font-mono text-xs">{o.source_record_id}</span>} />
            <KV k="Source URL" v={o.provenance_url ? <a href={o.provenance_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-secondary hover:underline">{o.provenance_url}<ExternalLink className="h-3 w-3" /></a> : "Not provided"} />
            <KV k="Data origin" v={o.data_origin} />
            <KV k="Collection date" v={fmtDate(o.observed_at)} />
            <KV k="Reporting date" v={fmtDate(o.reported_at)} />
            <KV k="Ingested" v={fmtDate(o.ingested_at, true)} />
            <KV k="Ingestion run" v={o.ingestion_run_id ? <span className="font-mono text-xs">{o.ingestion_run_id}</span> : "—"} />
          </dl>
        </Card>
        <Card title="Geography">
          <dl>
            <KV k="Area" v={`${o.geographic_area_name ?? "—"} (${o.geographic_area_id ?? "—"})`} />
            <KV k="Site" v={o.site_name} />
            <KV k="Coordinates" v={o.latitude != null ? `${o.latitude.toFixed(4)}, ${o.longitude?.toFixed(4)}` : "Not geocoded"} />
            {o.quality_flags.includes("COORDINATE_STATE_CENTROID") && <p className="mt-2 text-xs text-[#8a5a12]">Coordinates are a state centroid; the true sampling location is not published by the source.</p>}
          </dl>
        </Card>
        <Card title="Original source record" subtitle="Source-specific fields kept as metadata">
          <pre className="max-h-64 overflow-auto rounded bg-canvas p-3 font-mono text-[11px] leading-relaxed">{JSON.stringify(o.raw_source_record, null, 2)}</pre>
        </Card>
        <Card title="Same series, ±4 weeks"><MiniList items={o.related_same_series} /></Card>
        <Card title="Other streams within 50 km, ±2 weeks" subtitle={o.related_note}><MiniList items={o.related_nearby} /></Card>
        <Card title="Associated investigations" className="lg:col-span-2">
          {o.investigations.length ? (
            <ul className="space-y-1">{o.investigations.map((i) => <li key={i.id} className="flex items-center gap-2 text-sm"><Link href={`/investigations/${i.code}`} className="font-medium text-secondary hover:underline">{i.code}</Link>{i.title}<StatusBadge status={i.status} /></li>)}</ul>
          ) : <p className="text-sm text-muted">This observation is not cited as evidence in any investigation.</p>}
        </Card>
      </div>
    </>
  );
}
