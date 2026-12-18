import Link from "next/link";
export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-2">
      <p className="text-sm text-muted">Page not found.</p>
      <Link href="/dashboard" className="text-sm font-medium text-accent hover:underline">Go to the dashboard</Link>
    </div>
  );
}
