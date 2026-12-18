"use client";
import { AppShell } from "@/components/layout/app-shell";
import { AuthGate } from "@/lib/auth";
import { FiltersProvider } from "@/lib/filters";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthGate>
      <FiltersProvider>
        <AppShell>{children}</AppShell>
      </FiltersProvider>
    </AuthGate>
  );
}
