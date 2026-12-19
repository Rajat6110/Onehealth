"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserPlus } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge, Button, Card, cx, ErrorState, Field, inputCls, LoadingRows, PageHeader, Pagination, Select, Table, td, th } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { api, type Paged } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";

const ROLES = ["ADMIN", "RESEARCHER", "SURVEILLANCE_ANALYST", "REVIEWER", "VIEWER"];
type Member = { id: string; user_id: string; email: string; full_name: string; role: string; is_active: boolean; joined_at: string };

export default function SettingsPage() {
  const { can, me } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const [tab, setTab] = useState("organization");
  const org = useQuery({ queryKey: ["org"], queryFn: () => api<{ name: string; slug: string; data_retention_days: number }>("/organizations/current") });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api<{ name: string; permissions: string[] }[]>("/admin/roles") });
  const members = useQuery({ queryKey: ["members"], enabled: can("admin:users"), queryFn: () => api<Member[]>("/users") });
  const cfg = useQuery({ queryKey: ["runtime-config"], enabled: can("admin:settings"), queryFn: () => api<Record<string, unknown>>("/admin/config") });
  const [auditPage, setAuditPage] = useState(1);
  const audit = useQuery({ queryKey: ["audit", auditPage], enabled: can("audit:read") && tab === "audit", queryFn: () => api<Paged<{ id: number; created_at: string; action: string; entity_type: string | null; entity_id: string | null; details: Record<string, unknown> }>>("/admin/audit", { query: { page: auditPage, page_size: 25 } }) });
  const [orgForm, setOrgForm] = useState({ name: "", data_retention_days: 3650 });
  useEffect(() => { if (org.data) setOrgForm({ name: org.data.name, data_retention_days: org.data.data_retention_days }); }, [org.data]);
  const [newM, setNewM] = useState({ email: "", full_name: "", role: "VIEWER", password: "" });
  const saveOrg = useMutation({ mutationFn: () => api("/organizations/current", { method: "PATCH", body: orgForm }), onSuccess: () => { toast("Organisation saved"); qc.invalidateQueries({ queryKey: ["org"] }); }, onError: (e) => toast((e as Error).message, "error") });
  const addM = useMutation({ mutationFn: () => api("/users", { body: newM }), onSuccess: () => { toast("Member added"); setNewM({ email: "", full_name: "", role: "VIEWER", password: "" }); qc.invalidateQueries({ queryKey: ["members"] }); }, onError: (e) => toast((e as Error).message, "error") });
  const updM = useMutation({ mutationFn: (p: { id: string; role?: string; is_active?: boolean }) => api(`/users/${p.id}`, { method: "PATCH", body: p }), onSuccess: () => qc.invalidateQueries({ queryKey: ["members"] }), onError: (e) => toast((e as Error).message, "error") });
  const [prefs, setPrefs] = useState<Record<string, boolean>>({ new_signal: true, pending_review: true, source_failure: true, quality_warning: true, sampling_recommendation: true, investigation_update: false });
  useEffect(() => { const s = localStorage.getItem("ohs.notify"); if (s) setPrefs(JSON.parse(s)); }, []);

  const tabs = [["organization", "Organisation"], ["users", "Users & roles"], ["providers", "AI & models"], ["notifications", "Notifications"], ["audit", "Audit history"]];
  return (
    <>
      <PageHeader eyebrow="Administration" title="Settings" description={`Signed in as ${me?.user.email} (${me?.organization.role.replace("_", " ")}).`} />
      <div className="mb-4 flex flex-wrap gap-1 border-b border-line" role="tablist">
        {tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={cx("-mb-px border-b-2 px-3 py-2 text-sm", tab === k ? "border-accent font-medium text-accent" : "border-transparent text-muted hover:text-ink")}>{l}</button>)}
      </div>
      {tab === "organization" && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Organisation">
            {org.isLoading ? <LoadingRows /> : (
              <div className="space-y-3">
                <Field label="Name"><input className={inputCls} value={orgForm.name} disabled={!can("admin:settings")} onChange={(e) => setOrgForm({ ...orgForm, name: e.target.value })} /></Field>
                <Field label="Slug"><input className={inputCls} value={org.data?.slug ?? ""} disabled /></Field>
                <Field label="Data retention (days)" hint="Retention policy recorded for governance; observations are retracted rather than deleted for auditability.">
                  <input type="number" min={30} className={inputCls} value={orgForm.data_retention_days} disabled={!can("admin:settings")} onChange={(e) => setOrgForm({ ...orgForm, data_retention_days: Number(e.target.value) })} />
                </Field>
                {can("admin:settings") && <Button variant="primary" onClick={() => saveOrg.mutate()} loading={saveOrg.isPending}>Save</Button>}
              </div>
            )}
          </Card>
          <Card title="Your memberships">
            <ul className="space-y-1 text-sm">{me?.memberships.map((m) => <li key={m.organization_id} className="flex justify-between"><span>{m.organization_name}</span><Badge>{m.role}</Badge></li>)}</ul>
            <p className="mt-3 text-xs text-muted">Data is isolated per organisation; every query is scoped to the active workspace.</p>
          </Card>
        </div>
      )}
      {tab === "users" && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
          <Card title="Members" bodyClassName="p-0">
            {!can("admin:users") ? <p className="p-4 text-sm text-muted">Only administrators can manage users.</p> : members.isLoading ? <div className="p-4"><LoadingRows /></div> : members.error ? <div className="p-4"><ErrorState error={members.error} /></div> : (
              <Table><thead><tr>{["Name", "Email", "Role", "Active", "Joined"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
                <tbody>{members.data?.map((m) => (
                  <tr key={m.id}><td className={`${td} text-sm`}>{m.full_name}</td><td className={`${td} text-xs`}>{m.email}</td>
                    <td className={td}><Select label={`Role for ${m.full_name}`} className="h-8 w-48 text-xs" value={m.role} onChange={(v) => updM.mutate({ id: m.id, role: v })} options={ROLES.map((r) => ({ value: r, label: r.replace("_", " ") }))} /></td>
                    <td className={td}><input type="checkbox" aria-label={`Active ${m.full_name}`} className="accent-[#176B68]" checked={m.is_active} onChange={(e) => updM.mutate({ id: m.id, is_active: e.target.checked })} /></td>
                    <td className={`${td} num text-xs`}>{fmtDate(m.joined_at)}</td></tr>))}</tbody></Table>
            )}
          </Card>
          <div className="space-y-4">
            {can("admin:users") && (
              <Card title="Add member">
                <div className="space-y-2">
                  <Field label="Full name"><input className={inputCls} value={newM.full_name} onChange={(e) => setNewM({ ...newM, full_name: e.target.value })} /></Field>
                  <Field label="Email"><input className={inputCls} type="email" value={newM.email} onChange={(e) => setNewM({ ...newM, email: e.target.value })} /></Field>
                  <Field label="Role"><Select label="Role" value={newM.role} onChange={(v) => setNewM({ ...newM, role: v })} options={ROLES.map((r) => ({ value: r, label: r.replace("_", " ") }))} /></Field>
                  <Field label="Initial password" hint="At least 10 characters; share it securely."><input className={inputCls} type="password" value={newM.password} onChange={(e) => setNewM({ ...newM, password: e.target.value })} /></Field>
                  <Button variant="primary" onClick={() => addM.mutate()} loading={addM.isPending}><UserPlus className="h-3.5 w-3.5" />Add member</Button>
                </div>
              </Card>
            )}
            <Card title="Roles and permissions">
              <div className="space-y-3">{roles.data?.map((r) => <div key={r.name}><p className="text-xs font-semibold">{r.name.replace("_", " ")}</p><p className="text-[11px] leading-relaxed text-muted">{r.permissions.join(", ")}</p></div>)}</div>
            </Card>
          </div>
        </div>
      )}
      {tab === "providers" && (
        <Card title="AI provider and model configuration" subtitle="Configured through environment variables on the server; keys are never shown or stored in the browser.">
          {!can("admin:settings") ? <p className="text-sm text-muted">Administrators only.</p> : cfg.isLoading ? <LoadingRows /> : (
            <dl className="grid gap-2 text-sm md:grid-cols-2">{Object.entries(cfg.data ?? {}).map(([k, v]) => (
              <div key={k} className="flex justify-between rounded border border-line px-3 py-2"><dt className="text-muted">{k.replace(/_/g, " ")}</dt><dd>{typeof v === "boolean" ? <Badge tone={v ? "accent" : "neutral"}>{v ? "yes" : "no"}</Badge> : String(v ?? "—")}</dd></div>))}
            </dl>
          )}
          <p className="mt-3 text-xs text-muted">To use a hosted model set <code>LLM_PROVIDER=gemini</code> with <code>GEMINI_API_KEY</code>, or <code>LLM_PROVIDER=openrouter</code> with <code>OPENROUTER_API_KEY</code>. Detection models are versioned in the Research lab and never replaced silently.</p>
        </Card>
      )}
      {tab === "notifications" && (
        <Card title="Notification preferences" subtitle="Which alert types to highlight for you (stored in this browser).">
          <div className="space-y-2">{Object.entries(prefs).map(([k, v]) => (
            <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" className="accent-[#176B68]" checked={v} onChange={(e) => { const n = { ...prefs, [k]: e.target.checked }; setPrefs(n); localStorage.setItem("ohs.notify", JSON.stringify(n)); }} />{k.replace(/_/g, " ")}</label>))}
          </div>
        </Card>
      )}
      {tab === "audit" && (
        <Card title="Audit history" subtitle="Consequential operations: logins, imports, rollbacks, reviews, approvals, configuration changes" bodyClassName="p-0">
          {!can("audit:read") ? <p className="p-4 text-sm text-muted">Requires the audit permission (administrators and reviewers).</p> : audit.isLoading ? <div className="p-4"><LoadingRows /></div> : (<>
            <Table><thead><tr>{["Time", "Action", "Entity", "Details"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{audit.data?.items.map((a) => <tr key={a.id}><td className={`${td} num text-xs`}>{fmtDate(a.created_at, true)}</td><td className={`${td} font-mono text-xs`}>{a.action}</td>
                <td className={`${td} text-xs`}>{a.entity_type} {a.entity_id?.slice(0, 12)}</td><td className={`${td} max-w-[420px] truncate text-[11px] text-muted`}>{JSON.stringify(a.details)}</td></tr>)}</tbody></Table>
            {audit.data && <div className="px-3 pb-3"><Pagination page={auditPage} pageSize={25} total={audit.data.total} onPage={setAuditPage} /></div>}
          </>)}
        </Card>
      )}
    </>
  );
}
