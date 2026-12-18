"use client";
import { useQuery } from "@tanstack/react-query";

export default function Home() {
  const { data, error } = useQuery({ queryKey: ["ready"], queryFn: () => fetch("/api/v1/health/ready").then((r) => r.json()) });
  return (
    <main className="p-10">
      <h1 className="text-2xl font-semibold">OneHealth Sentinel</h1>
      <pre className="mt-4 text-sm">{error ? "API unreachable" : JSON.stringify(data, null, 2)}</pre>
    </main>
  );
}
