"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export interface GlobalFilters { pathogen: string; area: string; range: string }
const DEFAULTS: GlobalFilters = { pathogen: "", area: "", range: "all" };
const Ctx = createContext<{ f: GlobalFilters; set: (p: Partial<GlobalFilters>) => void }>({ f: DEFAULTS, set: () => {} });

export function FiltersProvider({ children }: { children: ReactNode }) {
  const [f, setF] = useState<GlobalFilters>(DEFAULTS);
  useEffect(() => {
    try {
      const s = window.localStorage.getItem("ohs.filters");
      if (s) setF({ ...DEFAULTS, ...JSON.parse(s) });
    } catch {
      /* ignore */
    }
  }, []);
  const set = (p: Partial<GlobalFilters>) => setF((prev) => {
    const next = { ...prev, ...p };
    window.localStorage.setItem("ohs.filters", JSON.stringify(next));
    return next;
  });
  return <Ctx.Provider value={{ f, set }}>{children}</Ctx.Provider>;
}

export const useFilters = () => useContext(Ctx);

/** Convert the global range to ISO date bounds relative to a reference date (the latest data). */
export function rangeBounds(range: string, reference?: string | null): { date_from?: string; date_to?: string } {
  if (range === "all") return {};
  const ref = reference ? new Date(reference) : new Date();
  const weeks = { "4w": 4, "12w": 12, "26w": 26, "52w": 52 }[range] ?? 0;
  if (!weeks) return {};
  const from = new Date(ref.getTime() - weeks * 7 * 86400_000);
  return { date_from: from.toISOString() };
}
