"use client";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  Activity, Bell, Bot, ChevronDown, Database, FileText, FlaskConical, LayoutDashboard, LogOut, Map, Microscope, Radar, Settings, Siren, TableProperties,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useFilters } from "@/lib/filters";
import { Logo } from "./logo";
import { cx, Select } from "@/components/ui/primitives";

const NAV = [
  { section: "Monitor", items: [
    { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
    { href: "/surveillance", label: "Surveillance explorer", icon: TableProperties },
    { href: "/signals", label: "Signals", icon: Radar },
    { href: "/alerts", label: "Alerts", icon: Siren },
  ]},
  { section: "Investigate", items: [
    { href: "/investigations", label: "Investigations", icon: Microscope },
    { href: "/agents", label: "Agent operations", icon: Bot },
    { href: "/sampling", label: "Sampling planner", icon: Map },
    { href: "/reports", label: "Reports", icon: FileText },
  ]},
  { section: "Platform", items: [
    { href: "/data-sources", label: "Data observatory", icon: Database },
    { href: "/research", label: "Research lab", icon: FlaskConical },
    { href: "/settings", label: "Settings", icon: Settings },
  ]},
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { me, logout } = useAuth();
  const { f, set } = useFilters();
  const [menu, setMenu] = useState(false);
  const pathogens = useQuery({ queryKey: ["pathogens"], queryFn: () => api<{ id: string; name: string }[]>("/reference/pathogens"), staleTime: 600_000 });
  const regions = useQuery({ queryKey: ["regions"], queryFn: async () => {
    const [countries, regionsL] = await Promise.all([
      api<{ id: string; name: string }[]>("/reference/areas", { query: { level: "country" } }),
      api<{ id: string; name: string }[]>("/reference/areas", { query: { level: "region" } }),
    ]);
    return [...countries, ...regionsL];
  }, staleTime: 600_000 });
  const summary = useQuery({ queryKey: ["dash-mini"], queryFn: () => api<{ unread_alerts: number; has_synthetic_data: boolean; has_real_data: boolean }>("/dashboard/summary"), refetchInterval: 60_000 });

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-line bg-surface md:flex">
        <Link href="/dashboard" className="flex items-center gap-2 border-b border-line px-4 py-3.5">
          <Logo />
          <div className="leading-tight">
            <p className="text-sm font-semibold tracking-tight">OneHealth Sentinel</p>
            <p className="text-[10px] uppercase tracking-wider text-muted">Surveillance intelligence</p>
          </div>
        </Link>
        <nav className="flex-1 overflow-y-auto px-2 py-3" aria-label="Main">
          {NAV.map((g) => (
            <div key={g.section} className="mb-4">
              <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted">{g.section}</p>
              {g.items.map((it) => {
                const active = pathname === it.href || pathname.startsWith(it.href + "/");
                return (
                  <Link key={it.href} href={it.href} aria-current={active ? "page" : undefined}
                    className={cx("relative flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm", active ? "text-accent" : "text-ink/80 hover:bg-canvas")}>
                    {active && <motion.span layoutId="nav-active" className="absolute inset-0 rounded-md bg-accent-soft" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
                    <it.icon className="relative h-4 w-4" aria-hidden />
                    <span className="relative">{it.label}</span>
                    {it.href === "/alerts" && !!summary.data?.unread_alerts && (
                      <span className="num relative ml-auto rounded bg-critical px-1.5 text-[10px] font-semibold text-white">{summary.data.unread_alerts}</span>
                    )}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="border-t border-line px-4 py-3 text-[11px] text-muted">
          Decision support only. No automated outbreak declarations.
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex flex-wrap items-center gap-2 border-b border-line bg-surface/95 px-4 py-2 backdrop-blur">
          <div className="mr-2 min-w-0 max-w-[220px]">
            <p className="truncate text-xs text-muted">Workspace</p>
            <p className="truncate text-sm font-medium" title={me?.organization.organization_name}>{me?.organization.organization_name ?? "…"}</p>
          </div>
          <div className="flex flex-1 flex-wrap items-center gap-2">
            <Select label="Location" className="h-8 w-40 text-xs" value={f.area} onChange={(v) => set({ area: v })}
              options={[{ value: "", label: "All locations" }, ...(regions.data ?? []).map((r) => ({ value: r.id, label: r.name }))]} />
            <Select label="Pathogen" className="h-8 w-40 text-xs" value={f.pathogen} onChange={(v) => set({ pathogen: v })}
              options={[{ value: "", label: "All pathogens" }, ...(pathogens.data ?? []).map((p) => ({ value: p.id, label: p.name }))]} />
            <Select label="Date range" className="h-8 w-32 text-xs" value={f.range} onChange={(v) => set({ range: v })}
              options={[{ value: "all", label: "All dates" }, { value: "4w", label: "Last 4 weeks" }, { value: "12w", label: "Last 12 weeks" }, { value: "26w", label: "Last 26 weeks" }, { value: "52w", label: "Last 52 weeks" }]} />
          </div>
          {summary.data?.has_synthetic_data && (
            <span className="hidden items-center gap-1 rounded border border-synthetic/25 bg-synthetic-soft px-2 py-1 text-[11px] font-medium text-synthetic lg:inline-flex" title="This workspace contains simulated data">
              <FlaskConical className="h-3 w-3" aria-hidden /> Simulated data
            </span>
          )}
          <Link href="/alerts" className="relative rounded-md p-2 text-muted hover:bg-canvas" aria-label={`Alerts, ${summary.data?.unread_alerts ?? 0} unread`}>
            <Bell className="h-4 w-4" />
            {!!summary.data?.unread_alerts && <span className="absolute right-1 top-1 h-2 w-2 rounded-full bg-critical" />}
          </Link>
          <div className="relative">
            <button onClick={() => setMenu((m) => !m)} className="flex items-center gap-2 rounded-md px-2 py-1 hover:bg-canvas" aria-expanded={menu} aria-haspopup="menu">
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-accent text-xs font-semibold text-white">
                {me?.user.full_name.split(" ").map((s) => s[0]).slice(0, 2).join("") ?? "?"}
              </span>
              <span className="hidden text-left leading-tight sm:block">
                <span className="block text-xs font-medium">{me?.user.full_name}</span>
                <span className="block text-[10px] text-muted">{me?.organization.role.replace("_", " ")}</span>
              </span>
              <ChevronDown className="h-3.5 w-3.5 text-muted" aria-hidden />
            </button>
            {menu && (
              <div role="menu" className="absolute right-0 mt-1 w-52 rounded-md border border-line bg-surface p-1 shadow-lg">
                <p className="px-2 py-1.5 text-xs text-muted">{me?.user.email}</p>
                <Link role="menuitem" href="/settings" className="flex items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-canvas"><Settings className="h-3.5 w-3.5" />Settings</Link>
                <button role="menuitem" onClick={logout} className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-canvas"><LogOut className="h-3.5 w-3.5" />Sign out</button>
              </div>
            )}
          </div>
        </header>
        <motion.main key={pathname} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.18 }} className="mx-auto w-full max-w-[1500px] flex-1 px-4 py-5 md:px-6">
          {children}
        </motion.main>
      </div>
    </div>
  );
}

export const ActivityIcon = Activity;
