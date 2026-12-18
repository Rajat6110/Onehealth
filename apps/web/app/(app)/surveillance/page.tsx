"use client";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Card, EmptyState, ErrorState, inputCls, LoadingRows, OriginBadge, PageHeader, Pagination, Select, Table, td, th } from "@/components/ui/primitives";
import { api, type Paged } from "@/lib/api";
import { rangeBounds, useFilters } from "@/lib/filters";
import { fmtDate, fmtNum, titleCase } from "@/lib/format";
import type { Observation } from "@/lib/types";

export default function Explorer() {
  const { f } = useFilters();
  const [type, setType] = useState("");
  const [source, setSource] = useState("");
  const [origin, setOrigin] = useState("");
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [sort, setSort] = useState("observed_at:desc");
  const [page, setPage] = useState(1);
  useEffect(() => { const t = setTimeout(() => setDebounced(q), 300); return () => clearTimeout(t); }, [q]);
  useEffect(() => setPage(1), [type, source, origin, debounced, sort, f]);
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api<{ id: string; name: string }[]>("/sources") });
  const latest = useQuery({ queryKey: ["summary-lite"], queryFn: () => api<{ latest_observation: string }>("/dashboard/summary") });
  const [sortCol, order] = sort.split(":");
  const data = useQuery({
    queryKey: ["observations", type, source, origin, debounced, sort, page, f],
    queryFn: () => api<Paged<Observation>>("/observations", { query: {
      observation_type: type || undefined, source_id: source || undefined, synthetic: origin === "" ? undefined : origin === "synthetic",
      pathogen_id: f.pathogen || undefined, geography_id: f.area || undefined, q: debounced || undefined, sort: sortCol, order, page, page_size: 25,
      ...rangeBounds(f.range, latest.data?.latest_observation) } }),
  });
  return (
    <>
      <PageHeader eyebrow="Surveillance explorer" title="Observations" description="Every canonical observation with its provenance. Missing values are shown as missing, never as zero." />
      <Card bodyClassName="p-0">
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <div className="relative w-64">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted" aria-hidden />
            <input aria-label="Search observations" placeholder="Search record ID or area…" className={`${inputCls} pl-8`} value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <Select label="Observation type" className="w-40" value={type} onChange={setType}
            options={[{ value: "", label: "All types" }, ...["wastewater", "clinical", "animal", "environmental", "genomic", "amr", "report"].map((t) => ({ value: t, label: titleCase(t) }))]} />
          <Select label="Source" className="w-56" value={source} onChange={setSource} options={[{ value: "", label: "All sources" }, ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))]} />
          <Select label="Origin" className="w-40" value={origin} onChange={setOrigin} options={[{ value: "", label: "Real and simulated" }, { value: "real", label: "Real only" }, { value: "synthetic", label: "Simulated only" }]} />
          <Select label="Sort" className="w-44" value={sort} onChange={setSort} options={[
            { value: "observed_at:desc", label: "Newest first" }, { value: "observed_at:asc", label: "Oldest first" },
            { value: "value:desc", label: "Highest value" }, { value: "ingested_at:desc", label: "Recently ingested" }]} />
        </div>
        <div className="p-3">
          {data.isLoading ? <LoadingRows rows={8} /> : data.error ? <ErrorState error={data.error} retry={() => data.refetch()} /> : !data.data?.items.length ? (
            <EmptyState title="No observations match" body="Adjust the filters or ingest data from the Data observatory." />
          ) : (
            <>
              <Table>
                <thead><tr>{["Observation", "Source", "Type", "Pathogen", "Date", "Location", "Value", "Quality flags", "Origin"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
                <tbody>
                  {data.data.items.map((o) => (
                    <tr key={o.id} className="hover:bg-canvas">
                      <td className={td}><Link href={`/surveillance/${o.id}`} className="font-mono text-xs text-secondary hover:underline">{o.id.slice(0, 8)}</Link>
                        <div className="max-w-[180px] truncate text-[11px] text-muted" title={o.source_record_id ?? ""}>{o.source_record_id}</div></td>
                      <td className={`${td} max-w-[180px] truncate text-xs`} title={o.source_name ?? ""}>{o.source_name}</td>
                      <td className={`${td} text-xs`}>{titleCase(o.observation_type)}</td>
                      <td className={`${td} text-xs`}>{o.pathogen_name ?? "—"}</td>
                      <td className={`${td} num text-xs`}>{fmtDate(o.observed_at)}</td>
                      <td className={`${td} max-w-[180px] truncate text-xs`}>{o.geographic_area_name ?? "—"}<div className="truncate text-[11px] text-muted">{o.site_name}</div></td>
                      <td className={`${td} num text-xs`}>{o.value === null ? <Badge tone="warning">missing</Badge> : <>{fmtNum(o.value, 2)} <span className="text-muted">{o.unit}</span></>}</td>
                      <td className={td}><div className="flex max-w-[200px] flex-wrap gap-1">{o.quality_flags.length ? o.quality_flags.slice(0, 2).map((q) => <Badge key={q} tone="warning">{q.replace(/_/g, " ").toLowerCase()}</Badge>) : <span className="text-xs text-muted">none</span>}{o.quality_flags.length > 2 && <Badge>+{o.quality_flags.length - 2}</Badge>}</div></td>
                      <td className={td}><OriginBadge synthetic={o.is_synthetic} origin={o.data_origin} /></td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              <Pagination page={page} pageSize={25} total={data.data.total} onPage={setPage} />
            </>
          )}
        </div>
      </Card>
    </>
  );
}
