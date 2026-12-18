"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import Link from "next/link";
import { Badge, Button, Card, ErrorState, LoadingRows, OriginBadge, PageHeader, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtDate, fmtNum, titleCase } from "@/lib/format";

export type Source = { id: string; key: string; name: string; connector_type: string; source_kind: string; description: string; homepage_url: string | null; license: string | null;
  update_frequency: string | null; reliability_score: number; dependency_group: string | null; status: string; is_synthetic: boolean; last_attempt_at: string | null;
  last_success_at: string | null; last_error: string | null; observation_count: number | null };
type Run = { id: string; source_name: string; status: string; trigger: string; created_at: string; finished_at: string | null; records_received: number; records_accepted: number; records_rejected: number; file_name: string | null; error_message: string | null; quality: { status: string } | null };

export default function DataSources() {
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => api<Source[]>("/sources") });
  const runs = useQuery({ queryKey: ["runs"], queryFn: () => api<Paged<Run>>("/ingestion", { query: { page_size: 15 } }) });
  const synth = useMutation({ mutationFn: () => api<{ records_accepted: number; status: string }>("/ingestion/synthetic", { body: {} }),
    onSuccess: (r) => { toast(`Simulated dataset loaded: ${r.records_accepted.toLocaleString()} records (${r.status}).`); qc.invalidateQueries(); }, onError: (e) => toast((e as Error).message, "error") });
  return (
    <>
      <PageHeader eyebrow="Data observatory" title="Data sources and ingestion"
        description="Connectors, their configuration status and every ingestion run. A source is only shown as configured after it has been configured or has imported data successfully."
        actions={can("ingestion:upload") && <Button onClick={() => synth.mutate()} loading={synth.isPending}><FlaskConical className="h-3.5 w-3.5" />Generate synthetic dataset</Button>} />
      {sources.isLoading ? <LoadingRows rows={6} /> : sources.error ? <ErrorState error={sources.error} retry={() => sources.refetch()} /> : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {sources.data?.map((s) => (
            <Link key={s.id} href={`/data-sources/${s.id}`} className="group rounded-lg border border-line bg-surface p-4 transition hover:border-accent/40 hover:shadow-sm">
              <div className="flex items-start justify-between gap-2">
                <p className="text-sm font-semibold group-hover:text-accent">{s.name}</p>
                <StatusBadge status={s.status} />
              </div>
              <p className="mt-1 line-clamp-2 text-xs text-muted">{s.description}</p>
              <div className="mt-3 flex flex-wrap gap-1.5">
                <Badge>{titleCase(s.source_kind)}</Badge><Badge>{s.connector_type}</Badge>{s.is_synthetic && <OriginBadge synthetic />}
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-y-1 text-[11px] text-muted">
                <dt>Records</dt><dd className="num text-right text-ink">{fmtNum(s.observation_count ?? 0)}</dd>
                <dt>Last successful sync</dt><dd className="text-right text-ink">{s.last_success_at ? ago(s.last_success_at) : "never"}</dd>
                <dt>Update frequency</dt><dd className="text-right">{s.update_frequency ?? "—"}</dd>
                <dt>Reliability</dt><dd className="num text-right">{s.reliability_score.toFixed(2)}</dd>
              </dl>
              {s.last_error && <p className="mt-2 line-clamp-2 rounded bg-critical-soft px-2 py-1 text-[11px] text-critical">{s.last_error}</p>}
            </Link>
          ))}
        </div>
      )}
      <Card className="mt-4" title="Recent ingestion runs" bodyClassName="p-0">
        {runs.isLoading ? <div className="p-4"><LoadingRows /></div> : (
          <Table>
            <thead><tr>{["Run", "Source", "Trigger", "Started", "Received", "Accepted", "Rejected", "Quality", "Status"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
            <tbody>{runs.data?.items.map((r) => (
              <tr key={r.id}><td className={`${td} font-mono text-xs`}>{r.id.slice(0, 8)}{r.file_name && <div className="font-sans text-[11px] text-muted">{r.file_name}</div>}</td>
                <td className={`${td} max-w-[220px] truncate text-xs`}>{r.source_name}</td><td className={`${td} text-xs`}>{r.trigger}</td><td className={`${td} num text-xs`}>{fmtDate(r.created_at, true)}</td>
                <td className={`${td} num text-xs`}>{r.records_received}</td><td className={`${td} num text-xs`}>{r.records_accepted}</td><td className={`${td} num text-xs`}>{r.records_rejected}</td>
                <td className={td}><StatusBadge status={r.quality?.status} /></td><td className={td}><StatusBadge status={r.status} />{r.error_message && <div className="max-w-[240px] truncate text-[11px] text-muted" title={r.error_message}>{r.error_message}</div>}</td></tr>))}
              {!runs.data?.items.length && <tr><td className={`${td} text-sm text-muted`} colSpan={9}>No ingestion runs yet.</td></tr>}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}
