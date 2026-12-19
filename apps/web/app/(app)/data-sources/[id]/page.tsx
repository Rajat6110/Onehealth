"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, RefreshCw, Undo2, Upload } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useState } from "react";
import { Badge, Button, Card, ErrorState, Field, inputCls, LoadingRows, OriginBadge, PageHeader, Pagination, Select, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, download, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate, fmtNum, titleCase } from "@/lib/format";
import type { Observation } from "@/lib/types";
import type { Source } from "../page";

type SourceDetail = Source & { config: Record<string, unknown>; schema: Record<string, unknown> };
type Preview = { preview_id?: string; columns: string[]; kind: string; mapping: Record<string, string | null>; fields: string[]; row_count: number; preview: Record<string, string>[];
  mapping_error?: string; validation: { received: number; accepted: number; rejected: number; counts: Record<string, number>; quality_status: string; missing_values: number; duplicates: number } | null;
  errors?: { row_number: number | null; code: string; message: string; field: string | null }[] };
type Run = { id: string; status: string; trigger: string; created_at: string; records_received: number; records_accepted: number; records_rejected: number; file_name: string | null; error_message: string | null; quality: { status: string; counts: Record<string, number> } | null };

const FILE_TYPES = new Set(["cdc_nwss_file", "wahis_file", "glass_file", "ncbi_file", "idsp_register", "upload"]);

export default function SourceDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState<"overview" | "upload" | "runs" | "records" | "schema">("overview");
  const s = useQuery({ queryKey: ["source", id], queryFn: () => api<SourceDetail>(`/sources/${id}`) });
  const [runPage, setRunPage] = useState(1);
  const runs = useQuery({ queryKey: ["source-runs", id, runPage], queryFn: () => api<Paged<Run>>(`/sources/${id}/runs`, { query: { page: runPage, page_size: 15 } }) });
  const [recPage, setRecPage] = useState(1);
  const records = useQuery({ queryKey: ["source-records", id, recPage], enabled: tab === "records", queryFn: () => api<Paged<Observation>>("/observations", { query: { source_id: id, page: recPage, page_size: 20 } }) });
  const [configText, setConfigText] = useState<string | null>(null);

  const sync = useMutation({ mutationFn: (force: boolean) => api<{ mode: string; result?: { status: string } }>(`/sources/${id}/sync`, { method: "POST", query: { force } }),
    onSuccess: (r) => { toast(r.result ? `Sync finished: ${r.result.status}` : "Sync queued"); qc.invalidateQueries({ queryKey: ["source-runs", id] }); qc.invalidateQueries({ queryKey: ["source", id] }); },
    onError: (e) => toast((e as Error).message, "error") });
  const toggle = useMutation({ mutationFn: (action: "enable" | "disable") => api(`/sources/${id}/${action}`, { method: "POST" }),
    onSuccess: () => { toast("Source updated"); qc.invalidateQueries({ queryKey: ["source", id] }); }, onError: (e) => toast((e as Error).message, "error") });
  const saveConfig = useMutation({ mutationFn: () => api(`/sources/${id}/config`, { method: "PUT", body: { config: JSON.parse(configText ?? "{}") } }),
    onSuccess: () => { toast("Configuration saved as a new version"); setConfigText(null); qc.invalidateQueries({ queryKey: ["source", id] }); }, onError: (e) => toast((e as Error).message, "error") });
  const rollback = useMutation({ mutationFn: (runId: string) => api<{ observations_retracted: number }>(`/ingestion/${runId}/rollback`, { method: "POST" }),
    onSuccess: (r) => { toast(`Rolled back: ${r.observations_retracted} observations retracted (kept for audit)`); qc.invalidateQueries(); }, onError: (e) => toast((e as Error).message, "error") });

  if (s.isLoading) return <LoadingRows rows={10} />;
  if (s.error || !s.data) return <ErrorState error={s.error} retry={() => s.refetch()} />;
  const src = s.data;
  const fileSource = FILE_TYPES.has(src.connector_type);
  const tabs = ["overview", ...(fileSource ? ["upload"] : []), "runs", "records", "schema"] as const;
  return (
    <>
      <Link href="/data-sources" className="mb-3 inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="h-3.5 w-3.5" />Data observatory</Link>
      <PageHeader eyebrow={titleCase(src.source_kind)} title={src.name} description={src.description}
        actions={<>
          <StatusBadge status={src.status} />{src.is_synthetic && <OriginBadge synthetic />}
          {can("sources:manage") && src.connector_type === "cdc_nwss" && <>
            <Button onClick={() => sync.mutate(false)} loading={sync.isPending} disabled={src.status === "DISABLED"}><RefreshCw className="h-3.5 w-3.5" />Run ingestion</Button>
            <Button variant="ghost" onClick={() => sync.mutate(true)} disabled={src.status === "DISABLED"}>Force sync</Button></>}
          {can("sources:manage") && (src.status === "DISABLED" ? <Button onClick={() => toggle.mutate("enable")}>Enable</Button> : <Button variant="danger" onClick={() => toggle.mutate("disable")}>Disable connector</Button>)}
        </>} />
      <div className="mb-4 flex gap-1 border-b border-line" role="tablist">
        {tabs.map((t) => <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t as typeof tab)} className={`-mb-px border-b-2 px-3 py-2 text-sm capitalize ${tab === t ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-ink"}`}>{t === "upload" ? "Upload & validate" : t === "records" ? "Imported records" : t === "runs" ? "Logs" : t}</button>)}
      </div>
      {tab === "overview" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Source">
            <dl className="space-y-1.5 text-sm">
              {[["Connector", src.connector_type], ["Homepage", src.homepage_url ? <a href={src.homepage_url} target="_blank" rel="noreferrer" className="text-secondary hover:underline">{src.homepage_url}</a> : "—"],
                ["Licence", src.license], ["Update frequency", src.update_frequency], ["Reliability score", src.reliability_score.toFixed(2)],
                ["Dependency group", src.dependency_group ?? "—"], ["Records", fmtNum(src.observation_count ?? 0)], ["Last attempt", fmtDate(src.last_attempt_at, true)], ["Last success", fmtDate(src.last_success_at, true)]].map(([k, v]) => (
                <div key={String(k)} className="grid grid-cols-[150px_minmax(0,1fr)] gap-2"><dt className="text-muted">{k}</dt><dd className="break-words">{v ?? "—"}</dd></div>))}
            </dl>
            {src.last_error && <p className="mt-3 rounded bg-critical-soft px-2 py-1.5 text-xs text-critical">Last error: {src.last_error}</p>}
            <p className="mt-3 text-[11px] text-muted">Sources sharing a dependency group come from the same upstream provider; evidence fusion never counts them as independent.</p>
          </Card>
          <Card title="Configuration" subtitle="Versioned; saving creates a new configuration version">
            {configText === null ? (<>
              <pre className="max-h-64 overflow-auto rounded bg-canvas p-3 text-[11px]">{JSON.stringify(src.config, null, 2)}</pre>
              {can("sources:manage") && src.connector_type === "cdc_nwss" && <Button size="sm" className="mt-2" onClick={() => setConfigText(JSON.stringify(src.config, null, 2))}>Configure connector</Button>}
            </>) : (<>
              <textarea aria-label="Connector configuration JSON" className={`${inputCls} h-48 py-2 font-mono text-xs`} value={configText} onChange={(e) => setConfigText(e.target.value)} />
              <div className="mt-2 flex gap-2"><Button size="sm" variant="primary" onClick={() => saveConfig.mutate()} loading={saveConfig.isPending}>Save</Button><Button size="sm" variant="ghost" onClick={() => setConfigText(null)}>Cancel</Button></div>
            </>)}
          </Card>
        </div>
      )}
      {tab === "upload" && <UploadPanel source={src} onDone={() => { qc.invalidateQueries(); setTab("runs"); }} />}
      {tab === "runs" && (
        <Card bodyClassName="p-0">
          {runs.isLoading ? <div className="p-4"><LoadingRows /></div> : (<>
            <Table>
              <thead><tr>{["Run", "Trigger", "Started", "Received", "Accepted", "Rejected", "Quality", "Status", ""].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{runs.data?.items.map((r) => (
                <tr key={r.id}>
                  <td className={`${td} font-mono text-xs`}>{r.id.slice(0, 8)}<div className="font-sans text-[11px] text-muted">{r.file_name}</div></td><td className={`${td} text-xs`}>{r.trigger}</td>
                  <td className={`${td} num text-xs`}>{fmtDate(r.created_at, true)}</td><td className={`${td} num text-xs`}>{r.records_received}</td><td className={`${td} num text-xs`}>{r.records_accepted}</td>
                  <td className={`${td} num text-xs`}>{r.records_rejected}</td>
                  <td className={td}><StatusBadge status={r.quality?.status} />{r.quality && <div className="max-w-[220px] text-[10px] text-muted">{Object.entries(r.quality.counts).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(" · ")}</div>}</td>
                  <td className={td}><StatusBadge status={r.status} />{r.error_message && <div className="max-w-[260px] text-[11px] text-muted">{r.error_message}</div>}</td>
                  <td className={td}><div className="flex gap-1">
                    {r.records_rejected > 0 && <Button size="sm" variant="ghost" onClick={() => download(`/ingestion/${r.id}/errors.csv`, `ingestion-${r.id}-errors.csv`)}><Download className="h-3 w-3" />Errors</Button>}
                    {can("sources:manage") && ["SUCCEEDED", "FAILED"].includes(r.status) && r.records_accepted > 0 && <Button size="sm" variant="ghost" onClick={() => confirm("Retract every observation from this run? They are kept for audit but hidden from analysis.") && rollback.mutate(r.id)}><Undo2 className="h-3 w-3" />Roll back</Button>}
                  </div></td>
                </tr>))}
                {!runs.data?.items.length && <tr><td colSpan={9} className={`${td} text-sm text-muted`}>No runs yet.</td></tr>}
              </tbody>
            </Table>
            {runs.data && <div className="px-3 pb-3"><Pagination page={runPage} pageSize={15} total={runs.data.total} onPage={setRunPage} /></div>}
          </>)}
        </Card>
      )}
      {tab === "records" && (
        <Card bodyClassName="p-0">
          {records.isLoading ? <div className="p-4"><LoadingRows /></div> : (<>
            <Table>
              <thead><tr>{["Observation", "Type", "Date", "Area", "Value", "Flags", "Origin"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{records.data?.items.map((o) => (
                <tr key={o.id}><td className={td}><Link href={`/surveillance/${o.id}`} className="font-mono text-xs text-secondary hover:underline">{o.id.slice(0, 8)}</Link></td><td className={`${td} text-xs`}>{o.observation_type}</td>
                  <td className={`${td} num text-xs`}>{fmtDate(o.observed_at)}</td><td className={`${td} text-xs`}>{o.geographic_area_name}</td>
                  <td className={`${td} num text-xs`}>{o.value === null ? <Badge tone="warning">missing</Badge> : `${fmtNum(o.value, 2)} ${o.unit ?? ""}`}</td>
                  <td className={`${td} text-[11px] text-muted`}>{o.quality_flags.join(", ") || "—"}</td><td className={td}><OriginBadge synthetic={o.is_synthetic} origin={o.data_origin} /></td></tr>))}
                {!records.data?.items.length && <tr><td colSpan={7} className={`${td} text-sm text-muted`}>No records imported from this source.</td></tr>}
              </tbody>
            </Table>
            {records.data && <div className="px-3 pb-3"><Pagination page={recPage} pageSize={20} total={records.data.total} onPage={setRecPage} /></div>}
          </>)}
        </Card>
      )}
      {tab === "schema" && <Card title="Schema"><pre className="overflow-auto rounded bg-canvas p-3 text-[11px]">{JSON.stringify(src.schema, null, 2)}</pre></Card>}
    </>
  );
}

function UploadPanel({ source, onDone }: { source: SourceDetail; onDone: () => void }) {
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState("clinical");
  const [synthetic, setSynthetic] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string | null>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [drag, setDrag] = useState(false);
  const fixedKind = ({ wahis_file: "animal", glass_file: "amr", ncbi_file: "genomic", idsp_register: "report", cdc_nwss_file: "wastewater" } as Record<string, string>)[source.connector_type];

  const runPreview = useCallback(async (f: File, m?: Record<string, string | null>) => {
    setBusy(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("file", f);
      fd.append("source_id", source.id);
      fd.append("kind", fixedKind ?? kind);
      fd.append("is_synthetic", String(synthetic));
      if (m) fd.append("mapping", JSON.stringify(m));
      const p = await api<Preview>("/ingestion/uploads/preview", { form: fd });
      setPreview(p);
      setMapping(p.mapping);
    } catch (e) {
      setError(e);
      setPreview(null);
    } finally {
      setBusy(false);
    }
  }, [source.id, kind, synthetic, fixedKind]);

  async function confirmImport() {
    if (!file || !preview?.preview_id) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const r = await api<{ records_accepted: number; records_rejected: number; status: string }>(`/ingestion/uploads/${preview.preview_id}/confirm`, { form: fd });
      toast(`Import ${r.status.toLowerCase()}: ${r.records_accepted} accepted, ${r.records_rejected} rejected`);
      onDone();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
      <Card title="1 · Choose file" subtitle="CSV, TSV, JSON or GeoJSON. Aggregated data only — files with personal identifiers are rejected.">
        <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files[0]; if (f) { setFile(f); setPreview(null); } }}
          className={`flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-6 text-center ${drag ? "border-accent bg-accent-soft" : "border-line"}`}>
          <Upload className="h-6 w-6 text-muted" />
          <p className="text-sm">{file ? file.name : "Drag and drop a file here"}</p>
          <label className="cursor-pointer text-xs font-medium text-accent hover:underline">Browse…<input type="file" className="sr-only" accept=".csv,.tsv,.json,.geojson,.txt" onChange={(e) => { const f = e.target.files?.[0]; if (f) { setFile(f); setPreview(null); } }} /></label>
        </div>
        <div className="mt-3 space-y-3">
          {!fixedKind && <Field label="Observation kind"><Select label="Kind" value={kind} onChange={setKind} options={["clinical", "wastewater", "animal", "environmental", "genomic", "amr", "report"].map((k) => ({ value: k, label: titleCase(k) }))} /></Field>}
          <label className="flex items-center gap-2 text-xs"><input type="checkbox" className="accent-[#7a5ea8]" checked={synthetic} onChange={(e) => setSynthetic(e.target.checked)} />These records are simulated (label them SIMULATED)</label>
          <Button variant="primary" className="w-full" disabled={!file} loading={busy && !preview} onClick={() => file && runPreview(file)}>Validate and preview</Button>
          <p className="text-[11px] text-muted">Templates: <code>datasets/samples/*_template.csv</code> in the repository.</p>
        </div>
      </Card>
      <div className="space-y-4">
        {!!error && <ErrorState error={error} />}
        {preview && (<>
          <Card title="2 · Column mapping" subtitle={`${preview.row_count} rows · ${preview.columns.length} columns · kind ${preview.kind}`}
            actions={source.connector_type !== "cdc_nwss_file" && <Button size="sm" onClick={() => file && runPreview(file, mapping)} loading={busy}>Re-validate with mapping</Button>}>
            {source.connector_type === "cdc_nwss_file" ? <p className="text-sm text-muted">CDC NWSS exports use a fixed, verified column mapping.</p> : (
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                {preview.fields.map((f) => (
                  <Field key={f} label={f + (f === "observed_at" ? " *" : "")}>
                    <Select label={f} value={mapping[f] ?? ""} onChange={(v) => setMapping({ ...mapping, [f]: v || null })} options={[{ value: "", label: "— not mapped —" }, ...preview.columns.map((c) => ({ value: c, label: c }))]} />
                  </Field>
                ))}
              </div>
            )}
            {preview.mapping_error && <p className="mt-2 text-sm text-critical">{preview.mapping_error}</p>}
          </Card>
          {preview.validation && (
            <Card title="3 · Validation" subtitle="Deterministic checks — no AI decides whether records are accepted"
              actions={<StatusBadge status={preview.validation.quality_status} />}>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
                {[["Received", preview.validation.received], ["Accepted", preview.validation.accepted], ["Rejected", preview.validation.rejected], ["Missing values", preview.validation.missing_values], ["Duplicates", preview.validation.duplicates]].map(([k, v]) => (
                  <div key={String(k)} className="rounded border border-line p-2"><p className="text-[11px] uppercase text-muted">{k}</p><p className="num text-lg font-semibold">{v}</p></div>))}
              </div>
              <p className="mt-2 text-xs text-muted">{Object.entries(preview.validation.counts).filter(([, v]) => v).map(([k, v]) => `${k.replace(/_/g, " ")}: ${v}`).join(" · ") || "No issues detected."}</p>
              {!!preview.errors?.length && (
                <div className="mt-3 max-h-40 overflow-auto rounded border border-line">
                  <Table><thead><tr>{["Row", "Code", "Message"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
                    <tbody>{preview.errors.slice(0, 50).map((e, i) => <tr key={i}><td className={`${td} num text-xs`}>{e.row_number}</td><td className={`${td} text-xs`}><Badge tone="critical">{e.code}</Badge></td><td className={`${td} text-xs`}>{e.message}</td></tr>)}</tbody></Table>
                </div>
              )}
              <div className="mt-3 flex items-center gap-3">
                <Button variant="primary" onClick={confirmImport} loading={busy} disabled={!preview.validation.accepted}>Confirm import of {preview.validation.accepted} records</Button>
                <span className="text-xs text-muted">The file must be unchanged since this preview. Imports can be rolled back.</span>
              </div>
            </Card>
          )}
          <Card title="Preview (first 20 rows)" bodyClassName="p-0">
            <Table><thead><tr>{preview.columns.map((c) => <th key={c} className={th}>{c}</th>)}</tr></thead>
              <tbody>{preview.preview.map((r, i) => <tr key={i}>{preview.columns.map((c) => <td key={c} className={`${td} whitespace-nowrap text-xs`}>{r[c] === "" ? <span className="text-warning">∅</span> : String(r[c])}</td>)}</tr>)}</tbody></Table>
          </Card>
        </>)}
      </div>
    </div>
  );
}
