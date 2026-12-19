"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileText } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Badge, Button, Card, EmptyState, ErrorState, Field, inputCls, LoadingRows, OriginBadge, PageHeader, Select, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, download, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, titleCase } from "@/lib/format";

type Report = { id: string; code: string; report_type: string; title: string; entity_id: string | null; status: string; contains_ai_text: boolean; is_synthetic: boolean | null;
  created_at: string; created_by: string | null; approved_by: string | null; approved_at: string | null; content?: { sections: Record<string, unknown> } };
const TYPES = [
  { value: "surveillance_summary", label: "Surveillance summary", needs: null }, { value: "investigation", label: "Investigation report", needs: "Investigation code (e.g. INV-2026-0001)" },
  { value: "signal", label: "Signal analysis", needs: "Signal code (e.g. SIG-2026-0001)" }, { value: "sampling", label: "Sampling recommendation", needs: "Plan code (e.g. SMP-2026-0001)" },
  { value: "data_quality", label: "Data-quality report", needs: null }, { value: "model_evaluation", label: "Model evaluation", needs: "Experiment code (e.g. EXP-2026-0001)" },
];

function Section({ name, value }: { name: string; value: unknown }) {
  return (
    <div className="border-b border-line py-3 last:border-0">
      <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">{titleCase(name)}</h3>
      {Array.isArray(value) ? (
        <ul className="space-y-1 text-sm">{value.slice(0, 60).map((v, i) => <li key={i} className="rounded bg-canvas px-2 py-1 text-xs">{typeof v === "object" && v ? Object.entries(v as Record<string, unknown>).map(([k, x]) => `${k}: ${typeof x === "object" ? JSON.stringify(x) : String(x)}`).join(" · ") : String(v)}</li>)}</ul>
      ) : typeof value === "object" && value ? (
        <dl className="space-y-1 text-sm">{Object.entries(value as Record<string, unknown>).map(([k, v]) => (
          <div key={k} className="grid grid-cols-[180px_minmax(0,1fr)] gap-2"><dt className="text-muted">{titleCase(k)}</dt><dd className="min-w-0 break-words text-xs">{typeof v === "object" ? <pre className="whitespace-pre-wrap font-mono text-[11px]">{JSON.stringify(v, null, 1)}</pre> : String(v ?? "—")}</dd></div>))}</dl>
      ) : <p className="text-sm">{String(value ?? "—")}</p>}
    </div>
  );
}

function ReportsInner() {
  const sp = useSearchParams();
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [type, setType] = useState("surveillance_summary");
  const [entity, setEntity] = useState("");
  const [open, setOpen] = useState<string | null>(sp.get("open"));
  const list = useQuery({ queryKey: ["reports"], queryFn: () => api<Paged<Report>>("/reports", { query: { page_size: 50 } }) });
  const detail = useQuery({ queryKey: ["report", open], enabled: !!open, queryFn: () => api<Report>(`/reports/${open}`) });
  useEffect(() => { if (!open && list.data?.items[0]) setOpen(list.data.items[0].code); }, [list.data, open]);
  const gen = useMutation({ mutationFn: () => api<Report>("/reports", { body: { report_type: type, entity_id: entity || null } }),
    onSuccess: (r) => { toast(`Report ${r.code} generated as draft`); setOpen(r.code); qc.invalidateQueries({ queryKey: ["reports"] }); }, onError: (e) => toast((e as Error).message, "error") });
  const approve = useMutation({ mutationFn: () => api(`/reports/${open}/approve`, { method: "POST" }),
    onSuccess: () => { toast("Report approved"); qc.invalidateQueries({ queryKey: ["report", open] }); qc.invalidateQueries({ queryKey: ["reports"] }); }, onError: (e) => toast((e as Error).message, "error") });
  const needs = TYPES.find((t) => t.value === type)?.needs;
  const r = detail.data;
  return (
    <>
      <PageHeader eyebrow="Reports" title="Reports" description="Reports are generated as drafts from stored evidence and model outputs. AI-written text is labelled, and only a reviewer can mark a report approved. Nothing is published automatically." />
      <div className="grid gap-4 xl:grid-cols-[360px_minmax(0,1fr)]">
        <div className="space-y-4">
          {can("reports:create") && (
            <Card title="Generate a report">
              <div className="space-y-3">
                <Field label="Report type"><Select label="Report type" value={type} onChange={(v) => { setType(v); setEntity(""); }} options={TYPES.map((t) => ({ value: t.value, label: t.label }))} /></Field>
                {needs && <Field label={needs}><input className={inputCls} value={entity} onChange={(e) => setEntity(e.target.value.trim())} /></Field>}
                <Button variant="primary" className="w-full" onClick={() => gen.mutate()} loading={gen.isPending} disabled={!!needs && !entity}><FileText className="h-3.5 w-3.5" />Generate draft</Button>
              </div>
            </Card>
          )}
          <Card title="All reports" bodyClassName="p-0">
            {list.isLoading ? <div className="p-4"><LoadingRows /></div> : !list.data?.items.length ? <EmptyState title="No reports yet" /> : (
              <ul className="divide-y divide-line">{list.data.items.map((x) => (
                <li key={x.id}><button onClick={() => setOpen(x.code)} className={`w-full px-4 py-2.5 text-left hover:bg-canvas ${open === x.code ? "bg-canvas" : ""}`}>
                  <div className="flex items-center justify-between gap-2"><span className="text-sm font-medium">{x.code}</span><StatusBadge status={x.status} /></div>
                  <p className="truncate text-xs text-muted">{x.title}</p><p className="text-[11px] text-muted">{fmtDate(x.created_at, true)}</p>
                </button></li>))}</ul>
            )}
          </Card>
        </div>
        <Card title={r ? r.title : "Report"} subtitle={r ? `${r.code} · ${titleCase(r.report_type)} · created by ${r.created_by ?? "system"} ${fmtDate(r.created_at, true)}` : undefined}
          actions={r && <>
            <Button size="sm" onClick={() => download(`/reports/${r.code}/export?format=pdf`, `${r.code}.pdf`)}><Download className="h-3 w-3" />PDF</Button>
            <Button size="sm" onClick={() => download(`/reports/${r.code}/export?format=csv`, `${r.code}.csv`)}>CSV</Button>
            <Button size="sm" onClick={() => download(`/reports/${r.code}/export?format=json`, `${r.code}.json`)}>JSON</Button>
            {can("reports:approve") && r.status !== "APPROVED" && <Button size="sm" variant="primary" onClick={() => approve.mutate()} loading={approve.isPending}><CheckCircle2 className="h-3 w-3" />Approve</Button>}
          </>}>
          {detail.isLoading ? <LoadingRows rows={8} /> : detail.error ? <ErrorState error={detail.error} /> : !r ? <EmptyState title="Select or generate a report" /> : (<>
            <div className="mb-3 flex flex-wrap gap-2">
              {r.status === "APPROVED" ? <Badge tone="accent">Human-approved by {r.approved_by} on {fmtDate(r.approved_at)}</Badge> : <Badge tone="warning">Draft — not approved</Badge>}
              {r.contains_ai_text ? <Badge tone="warning">Contains AI-generated draft text</Badge> : <Badge>No AI-generated text</Badge>}
              {r.is_synthetic && <OriginBadge synthetic />}
            </div>
            {Object.entries(r.content?.sections ?? {}).map(([k, v]) => <Section key={k} name={k} value={v} />)}
          </>)}
        </Card>
      </div>
    </>
  );
}

export default function ReportsPage() {
  return <Suspense><ReportsInner /></Suspense>;
}
