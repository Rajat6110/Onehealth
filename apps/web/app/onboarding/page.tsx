"use client";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Database, FlaskConical, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Logo } from "@/components/layout/logo";
import { Button, ErrorState } from "@/components/ui/primitives";
import { api, tokenStore } from "@/lib/api";
import type { Me } from "@/lib/auth";

export default function Onboarding() {
  const router = useRouter();
  useEffect(() => { if (!tokenStore.get()) router.replace("/login"); }, [router]);
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/auth/me") });
  const [choice, setChoice] = useState<"synthetic" | "upload" | "cdc">("synthetic");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setError(null);
    try {
      if (choice === "synthetic") {
        const r = await api<{ records_accepted: number }>("/ingestion/synthetic", { body: {} });
        await api("/signals/detect", { method: "POST" });
        setDone(`Loaded ${r.records_accepted.toLocaleString()} simulated observations and ran detection.`);
      } else {
        router.push("/data-sources");
        return;
      }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const options = [
    { key: "synthetic", icon: FlaskConical, title: "Synthetic demonstration dataset", body: "A fictional region with correlated wastewater, clinical, animal, environmental and genomic streams, including planted anomalies and artefacts. Labelled SIMULATED everywhere." },
    { key: "upload", icon: Upload, title: "Upload my own aggregated data", body: "CSV, JSON or GeoJSON with column mapping, validation preview and rollback. Personal identifiers are rejected." },
    { key: "cdc", icon: Database, title: "Connect CDC wastewater data", body: "Sync public NWSS metrics from data.cdc.gov, or import a CDC CSV export when offline." },
  ] as const;

  return (
    <div className="mx-auto max-w-2xl px-6 py-12">
      <div className="mb-8 flex items-center gap-2"><Logo className="h-7 w-7" /><span className="font-semibold">OneHealth Sentinel</span></div>
      <h1 className="text-2xl font-semibold tracking-tight">Welcome{me.data ? `, ${me.data.user.full_name.split(" ")[0]}` : ""}</h1>
      <p className="mt-1 text-sm text-muted">
        Your workspace <strong>{me.data?.organization.organization_name}</strong> is empty. Choose how to start; you can add more sources later.
        Your role: <strong>{me.data?.organization.role.replace("_", " ")}</strong>.
      </p>
      <div className="mt-6 space-y-3">
        {options.map((o) => (
          <button key={o.key} onClick={() => setChoice(o.key)} aria-pressed={choice === o.key}
            className={`flex w-full gap-3 rounded-lg border p-4 text-left transition ${choice === o.key ? "border-accent bg-accent-soft" : "border-line bg-surface hover:bg-canvas"}`}>
            <o.icon className="mt-0.5 h-5 w-5 text-accent" aria-hidden />
            <span><span className="block text-sm font-semibold">{o.title}</span><span className="mt-1 block text-xs leading-relaxed text-muted">{o.body}</span></span>
          </button>
        ))}
      </div>
      {!!error && <div className="mt-4"><ErrorState error={error} /></div>}
      {done ? (
        <div className="mt-6 flex items-center justify-between rounded-lg border border-accent/30 bg-accent-soft p-4 text-sm">
          <span className="flex items-center gap-2"><CheckCircle2 className="h-4 w-4 text-accent" />{done}</span>
          <Link href="/dashboard" className="font-medium text-accent hover:underline">Open dashboard →</Link>
        </div>
      ) : (
        <div className="mt-6 flex gap-2">
          <Button variant="primary" onClick={go} loading={busy}>Continue</Button>
          <Link href="/dashboard" className="inline-flex h-9 items-center px-3 text-sm text-muted hover:text-ink">Skip for now</Link>
        </div>
      )}
    </div>
  );
}
