"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCheck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, cx, EmptyState, ErrorState, inputCls, LoadingRows, PageHeader, Pagination, Select, StatusBadge } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, titleCase } from "@/lib/format";

type Alert = { id: string; alert_type: string; severity: string; title: string; body: string; entity_type: string | null; entity_id: string | null; status: string;
  assigned_to: string | null; notes: { by: string; at: string; text: string }[]; created_at: string };
const TYPES = ["new_signal", "investigation_update", "source_failure", "quality_warning", "pending_review", "sampling_recommendation"];

function linkFor(a: Alert): string | null {
  if (a.entity_type === "investigation") return null;
  if (a.entity_type === "signal") return null;
  if (a.entity_type === "sampling_plan") return "/sampling";
  if (a.entity_type === "ingestion_run") return "/data-sources";
  return null;
}

export default function AlertsPage() {
  const { can, me } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [type, setType] = useState("");
  const [status, setStatus] = useState("NEW,READ");
  const [page, setPage] = useState(1);
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const q = useQuery({ queryKey: ["alerts", type, status, page], queryFn: () => api<Paged<Alert> & { counts: Record<string, number> }>("/alerts", { query: { alert_type: type || undefined, status: status || undefined, page, page_size: 25 } }) });
  const members = useQuery({ queryKey: ["members"], enabled: can("admin:users"), queryFn: () => api<{ user_id: string; full_name: string }[]>("/users") });
  const act = useMutation({ mutationFn: (p: { id: string; action: string; assignee_user_id?: string; note?: string }) => api(`/alerts/${p.id}`, { body: p }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["alerts"] }); qc.invalidateQueries({ queryKey: ["dash-mini"] }); }, onError: (e) => toast((e as Error).message, "error") });
  const readAll = useMutation({ mutationFn: () => api("/alerts/read-all", { method: "POST" }), onSuccess: () => { qc.invalidateQueries({ queryKey: ["alerts"] }); qc.invalidateQueries({ queryKey: ["dash-mini"] }); } });
  const counts = q.data?.counts ?? {};
  return (
    <>
      <PageHeader eyebrow="Alert center" title="Alerts" description="Internal notifications for analysts and reviewers. The platform never sends public outbreak announcements."
        actions={<Button onClick={() => readAll.mutate()} loading={readAll.isPending}><CheckCheck className="h-3.5 w-3.5" />Mark all read</Button>} />
      <div className="mb-3 flex flex-wrap gap-2">
        {TYPES.map((t) => (
          <button key={t} onClick={() => { setType(type === t ? "" : t); setPage(1); }} aria-pressed={type === t}
            className={cx("rounded-md border px-2.5 py-1 text-xs", type === t ? "border-accent bg-accent-soft text-accent" : "border-line bg-surface hover:bg-canvas")}>
            {titleCase(t)} {counts[t] ? <span className="num ml-1 rounded bg-critical px-1 text-[10px] text-white">{counts[t]}</span> : null}
          </button>
        ))}
        <Select label="Status" className="h-8 w-40 text-xs" value={status} onChange={(v) => { setStatus(v); setPage(1); }} options={[{ value: "NEW,READ", label: "Open" }, { value: "NEW", label: "Unread" }, { value: "DISMISSED", label: "Dismissed" }, { value: "", label: "All" }]} />
      </div>
      <Card bodyClassName="p-0">
        {q.isLoading ? <div className="p-4"><LoadingRows rows={8} /></div> : q.error ? <div className="p-4"><ErrorState error={q.error} /></div> : !q.data?.items.length ? <EmptyState title="No alerts" /> : (
          <ul className="divide-y divide-line">
            {q.data.items.map((a) => {
              const href = a.entity_type === "investigation" ? null : linkFor(a);
              return (
                <li key={a.id} className={cx("px-4 py-3", a.status === "NEW" && "bg-secondary-soft/40")}>
                  <div className="flex flex-wrap items-start gap-3">
                    <span className={cx("mt-1.5 h-2 w-2 rounded-full", a.severity === "critical" ? "bg-critical" : a.severity === "warning" ? "bg-warning" : "bg-secondary")} aria-label={`severity ${a.severity}`} />
                    <div className="min-w-0 flex-1">
                      <p className={cx("text-sm", a.status === "NEW" && "font-semibold")}>{a.title}</p>
                      <p className="mt-0.5 text-xs text-muted">{a.body}</p>
                      <p className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-muted">
                        <Badge>{titleCase(a.alert_type)}</Badge><StatusBadge status={a.status} /><span>{ago(a.created_at)}</span>{a.assigned_to && <span>Assigned to {a.assigned_to}</span>}
                      </p>
                      {a.notes.map((n, i) => <p key={i} className="mt-1 rounded bg-canvas px-2 py-1 text-xs"><strong>{n.by}:</strong> {n.text}</p>)}
                      {noteFor === a.id && (
                        <div className="mt-2 flex gap-2"><input aria-label="Alert note" className={inputCls} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Add a note" />
                          <Button size="sm" variant="primary" onClick={() => { act.mutate({ id: a.id, action: "note", note }); setNote(""); setNoteFor(null); }}>Save</Button></div>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {a.entity_type === "investigation" ? <OpenInvestigation id={a.entity_id} /> : a.entity_type === "signal" ? <OpenSignal id={a.entity_id} /> : href && <Link href={href} className="inline-flex h-8 items-center px-2 text-xs text-secondary hover:underline">Open</Link>}
                      {a.status === "NEW" ? <Button size="sm" variant="ghost" onClick={() => act.mutate({ id: a.id, action: "read" })}>Mark read</Button> : a.status === "READ" && <Button size="sm" variant="ghost" onClick={() => act.mutate({ id: a.id, action: "unread" })}>Unread</Button>}
                      {can("alerts:manage") && <>
                        <Button size="sm" variant="ghost" onClick={() => setNoteFor(noteFor === a.id ? null : a.id)}>Note</Button>
                        {members.data ? (
                          <select aria-label="Assign reviewer" className="h-8 rounded-md border border-line bg-surface px-1 text-xs" value="" onChange={(e) => e.target.value && act.mutate({ id: a.id, action: "assign", assignee_user_id: e.target.value })}>
                            <option value="">Assign…</option>{members.data.map((m) => <option key={m.user_id} value={m.user_id}>{m.full_name}</option>)}
                          </select>
                        ) : <Button size="sm" variant="ghost" onClick={() => me && act.mutate({ id: a.id, action: "assign", assignee_user_id: me.user.id })}>Assign to me</Button>}
                        {a.status !== "DISMISSED" && <Button size="sm" variant="ghost" onClick={() => act.mutate({ id: a.id, action: "dismiss" })}>Dismiss</Button>}
                      </>}
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {q.data && <div className="px-4 pb-3"><Pagination page={page} pageSize={25} total={q.data.total} onPage={setPage} /></div>}
      </Card>
    </>
  );
}

function OpenInvestigation({ id }: { id: string | null }) {
  const q = useQuery({ queryKey: ["inv-code", id], enabled: !!id, queryFn: () => api<{ code: string }>(`/investigations/${id}`), staleTime: 300_000 });
  return q.data ? <Link href={`/investigations/${q.data.code}`} className="inline-flex h-8 items-center px-2 text-xs text-secondary hover:underline">Open investigation</Link> : null;
}
function OpenSignal({ id }: { id: string | null }) {
  const q = useQuery({ queryKey: ["sig-code", id], enabled: !!id, queryFn: () => api<{ code: string }>(`/signals/${id}`), staleTime: 300_000 });
  return q.data ? <Link href={`/signals/${q.data.code}`} className="inline-flex h-8 items-center px-2 text-xs text-secondary hover:underline">Open signal</Link> : null;
}
