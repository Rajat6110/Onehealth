"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, cx, EmptyState, ErrorState, LoadingRows, OriginBadge, PageHeader, Pagination, QualityBadge, Select, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useFilters } from "@/lib/filters";
import { fmtDate, fmtNum, titleCase } from "@/lib/format";
import type { Signal } from "@/lib/types";

const TABS = [
  { key: "NEW", label: "New" }, { key: "REQUIRES_ATTENTION", label: "Needs attention" }, { key: "UNDER_REVIEW", label: "Under review" },
  { key: "LINKED", label: "Linked to investigation" }, { key: "DISMISSED", label: "Dismissed" }, { key: "", label: "All" },
];

export default function SignalsPage() {
  const { f } = useFilters();
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState("");
  const [type, setType] = useState("");
  const [minScore, setMinScore] = useState("");
  const [method, setMethod] = useState("");
  const [sort, setSort] = useState("detected_at");
  const [page, setPage] = useState(1);
  useEffect(() => setPage(1), [tab, type, minScore, method, sort, f]);
  const q = useQuery({ queryKey: ["signals", tab, type, minScore, method, sort, page, f], queryFn: () => api<Paged<Signal> & { status_counts: Record<string, number> }>("/signals", {
    query: { status: tab || undefined, observation_type: type || undefined, min_score: minScore || undefined, method: method || undefined, sort,
             pathogen_id: f.pathogen || undefined, geography_id: f.area || undefined, page, page_size: 25 } }) });
  const detect = useMutation({
    mutationFn: () => api<{ mode: string; result?: { signals_created: number; signals_updated: number; series_analyzed: number } }>("/signals/detect", { method: "POST" }),
    onSuccess: (r) => { toast(r.result ? `Analysed ${r.result.series_analyzed} series: ${r.result.signals_created} new, ${r.result.signals_updated} updated signals.` : "Detection queued."); qc.invalidateQueries({ queryKey: ["signals"] }); },
    onError: (e) => toast((e as Error).message, "error"),
  });
  const counts = q.data?.status_counts ?? {};
  return (
    <>
      <PageHeader eyebrow="Signal intelligence" title="Detected signals"
        description="Statistical anomalies produced by the detector ensemble. A signal is a prompt for review, not a finding; it is never shown as a single outbreak-risk score."
        actions={can("signals:detect") && <Button variant="primary" onClick={() => detect.mutate()} loading={detect.isPending}><Play className="h-3.5 w-3.5" />Run detection</Button>} />
      <div className="mb-3 flex flex-wrap gap-1 border-b border-line" role="tablist">
        {TABS.map((t) => (
          <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
            className={cx("-mb-px border-b-2 px-3 py-2 text-sm", tab === t.key ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-ink")}>
            {t.label}{t.key && counts[t.key] ? <span className="num ml-1.5 rounded bg-canvas px-1.5 text-[11px]">{counts[t.key]}</span> : null}
          </button>
        ))}
      </div>
      <Card bodyClassName="p-0">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <Select label="Source type" className="w-40" value={type} onChange={setType} options={[{ value: "", label: "All streams" }, ...["wastewater", "clinical", "animal", "environmental", "genomic"].map((t) => ({ value: t, label: titleCase(t) }))]} />
          <Select label="Minimum strength" className="w-44" value={minScore} onChange={setMinScore} options={[{ value: "", label: "Any strength" }, { value: "3.5", label: "z ≥ 3.5" }, { value: "5", label: "z ≥ 5 (strong)" }]} />
          <Select label="Detector" className="w-44" value={method} onChange={setMethod} options={[{ value: "", label: "Any detector" }, ...["robust_z", "ewma", "cusum", "stl", "changepoint", "isolation_forest"].map((m) => ({ value: m, label: m }))]} />
          <Select label="Sort" className="w-40" value={sort} onChange={setSort} options={[{ value: "detected_at", label: "Most recent" }, { value: "score", label: "Strongest" }, { value: "window_end", label: "Latest window" }]} />
        </div>
        <div className="p-3">
          {q.isLoading ? <LoadingRows rows={8} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
            <EmptyState title="No signals" body="No signals match these filters. Run detection after new data arrives." />
          ) : (<>
            <Table>
              <thead><tr>{["Signal", "Stream", "Location", "Pathogen", "Window", "Observed / expected", "Persistence", "Detectors", "Quality", "Status", "Data"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{q.data.items.map((s) => (
                <tr key={s.id} className="hover:bg-canvas">
                  <td className={td}><Link href={`/signals/${s.code}`} className="font-medium text-secondary hover:underline">{s.code}</Link><div className="num text-[11px] text-muted">{fmtDate(s.detected_at)}</div></td>
                  <td className={`${td} text-xs`}>{titleCase(s.observation_type)}</td>
                  <td className={`${td} text-xs`}>{s.geographic_area_name}<div className="max-w-[160px] truncate text-[11px] text-muted">{s.site_name}</div></td>
                  <td className={`${td} text-xs`}>{s.pathogen_name ?? "—"}</td>
                  <td className={`${td} num text-xs`}>{fmtDate(s.window_start)} – {fmtDate(s.window_end)}</td>
                  <td className={`${td} num text-xs`}>{fmtNum(s.observed_value)} / {fmtNum(s.baseline_value)}<div><Badge tone={s.score >= 5 ? "critical" : "warning"}>z {s.score.toFixed(1)}</Badge></div></td>
                  <td className={`${td} num text-xs`}>{s.persistence_weeks} wk{s.persistence_weeks === 1 && <div><Badge>transient</Badge></div>}</td>
                  <td className={`${td} text-[11px] text-muted`}>{s.methods_triggered.join(", ")}</td>
                  <td className={td}><QualityBadge level={s.data_quality} /></td>
                  <td className={td}><StatusBadge status={s.status} /></td>
                  <td className={td}><OriginBadge synthetic={s.is_synthetic} /></td>
                </tr>))}
              </tbody>
            </Table>
            <Pagination page={page} pageSize={25} total={q.data.total} onPage={setPage} />
          </>)}
        </div>
      </Card>
    </>
  );
}
