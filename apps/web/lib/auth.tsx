"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, tokenStore } from "./api";

export interface Me {
  user: { id: string; email: string; full_name: string };
  organization: { organization_id: string; organization_name: string; organization_slug: string; role: string };
  permissions: string[];
  memberships: { organization_id: string; organization_name: string; organization_slug: string; role: string }[];
}

const Ctx = createContext<{ me: Me | undefined; can: (p: string) => boolean; logout: () => void; loading: boolean }>({
  me: undefined, can: () => false, logout: () => {}, loading: true,
});

export function AuthGate({ children }: { children: ReactNode }) {
  const router = useRouter();
  const qc = useQueryClient();
  const [hasToken, setHasToken] = useState<boolean | null>(null);
  useEffect(() => {
    const t = tokenStore.get();
    setHasToken(!!t);
    if (!t) router.replace(`/login?next=${encodeURIComponent(window.location.pathname)}`);
  }, [router]);
  const { data, isLoading } = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/auth/me"), enabled: !!hasToken, staleTime: 60_000 });
  const logout = () => {
    tokenStore.clear();
    qc.clear();
    router.replace("/login");
  };
  if (!hasToken) return null;
  return (
    <Ctx.Provider value={{ me: data, can: (p) => !!data?.permissions.includes(p), logout, loading: isLoading }}>{children}</Ctx.Provider>
  );
}

export const useAuth = () => useContext(Ctx);
