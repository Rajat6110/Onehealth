"use client";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Card, EmptyState, ErrorState, inputCls, LoadingRows, OriginBadge, PageHeader, Pagination, Select, StatusBadge, Table, td, th } from "@/components/ui/primitives";
import { api, type Paged } from "@/lib/api";
import { fmtDate, titleCase } from "@/lib/format";

type Inv = { id: string; code: string; title: string; status: string; verification_status: string | null; pathogen_name: string | null; geographic_area_name: string | null;
  created_at: string; triggering_signal_code: string | null; trigger_type: string | null; evidence_count: number; agent_count: number; reviewer: string | null; is_synthetic: boolean; headline: string | null };

export default function InvestigationsPage() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [deb, setDeb] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => { const t = setTimeout(() => setDeb(q), 300); return () => clearTimeout(t); }, [q]);
  useEffect(() => setPage(1), [status, deb]);
  const data = useQuery({ queryKey: ["investigations", status, deb, page], queryFn: () => api<Paged<Inv>>("/investigations", { query: { status: status || undefined, q: deb || undefined, page, page_size: 20 } }), refetchInterval: 15_000 });
  return (
    <>
      <PageHeader eyebrow="Investigation workspace" title="Investigations" description="Each investigation links a triggering signal to evidence, competing hypotheses, agent activity and human review. Create one from a signal." />
      <Card bodyClassName="p-0">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <div className="relative w-72"><Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted" /><input aria-label="Search investigations" className={`${inputCls} pl-8`} placeholder="Search code or title…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
          <Select label="Status" className="w-56" value={status} onChange={setStatus} options={[{ value: "", label: "All statuses" },
            ...["INITIAL_TRIAGE", "AGENTS_RUNNING", "AWAITING_REVIEW", "SUMMARY_APPROVED", "ADDITIONAL_EVIDENCE_REQUESTED", "SAMPLING_REQUESTED", "CONCLUSION_REJECTED", "CLOSED"].map((s) => ({ value: s, label: titleCase(s.toLowerCase()) }))]} />
        </div>
        <div className="p-3">
          {data.isLoading ? <LoadingRows rows={6} /> : data.error ? <ErrorState error={data.error} retry={() => data.refetch()} /> : !data.data?.items.length ? (
            <EmptyState title="No investigations yet" body="Open a signal and choose “Create investigation”." action={<Link href="/signals" className="text-sm font-medium text-accent hover:underline">Browse signals →</Link>} />
          ) : (<>
            <Table>
              <thead><tr>{["Investigation", "Trigger", "Location", "Pathogen", "Created", "Status", "Verification", "Evidence", "Agents", "Reviewer", "Data"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>{data.data.items.map((i) => (
                <tr key={i.id} className="hover:bg-canvas">
                  <td className={td}><Link href={`/investigations/${i.code}`} className="font-medium text-secondary hover:underline">{i.code}</Link><div className="max-w-[280px] truncate text-xs text-muted" title={i.title}>{i.title}</div></td>
                  <td className={`${td} text-xs`}>{i.triggering_signal_code ? <Link href={`/signals/${i.triggering_signal_code}`} className="hover:underline">{i.triggering_signal_code}</Link> : "manual"}<div className="text-[11px] text-muted">{titleCase(i.trigger_type)}</div></td>
                  <td className={`${td} text-xs`}>{i.geographic_area_name ?? "—"}</td>
                  <td className={`${td} text-xs`}>{i.pathogen_name ?? "—"}</td>
                  <td className={`${td} num text-xs`}>{fmtDate(i.created_at)}</td>
                  <td className={td}><StatusBadge status={i.status} /></td>
                  <td className={td}><StatusBadge status={i.verification_status} /></td>
                  <td className={`${td} num text-xs`}>{i.evidence_count}</td>
                  <td className={`${td} num text-xs`}>{i.agent_count}</td>
                  <td className={`${td} text-xs`}>{i.reviewer ?? "—"}</td>
                  <td className={td}><OriginBadge synthetic={i.is_synthetic} /></td>
                </tr>))}
              </tbody>
            </Table>
            <Pagination page={page} pageSize={20} total={data.data.total} onPage={setPage} />
          </>)}
        </div>
      </Card>
    </>
  );
}
