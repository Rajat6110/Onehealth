"use client";
import { FlaskConical } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Logo } from "@/components/layout/logo";
import { Button, ErrorState, Field, inputCls } from "@/components/ui/primitives";
import { api, tokenStore } from "@/lib/api";

const DEMO = [
  ["admin@sentinel.demo", "Administrator"], ["analyst@sentinel.demo", "Surveillance analyst"], ["researcher@sentinel.demo", "Researcher"],
  ["reviewer@sentinel.demo", "Reviewer"], ["viewer@sentinel.demo", "Viewer"],
];

function LoginForm() {
  const router = useRouter();
  const sp = useSearchParams();
  const [email, setEmail] = useState(sp.get("demo") ? "analyst@sentinel.demo" : "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const r = await api<{ access_token: string }>("/auth/login", { body: { email, password } });
      tokenStore.set(r.access_token);
      router.replace(sp.get("next") || "/dashboard");
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="flex flex-col justify-center px-6 py-10 sm:px-16">
        <Link href="/" className="mb-10 flex items-center gap-2"><Logo className="h-7 w-7" /><span className="font-semibold">OneHealth Sentinel</span></Link>
        <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
        <p className="mt-1 text-sm text-muted">Access your organisation&apos;s surveillance workspace.</p>
        <form onSubmit={submit} className="reveal mt-6 max-w-sm space-y-4">
          <Field label="Email"><input className={inputCls} type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
          <Field label="Password"><input className={inputCls} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          {!!error && <ErrorState error={error} />}
          <Button variant="primary" type="submit" loading={loading} className="w-full">Sign in</Button>
          <p className="text-xs text-muted">No account? <Link href="/register" className="font-medium text-accent hover:underline">Create a workspace</Link></p>
        </form>
      </div>
      <div className="hidden flex-col justify-center bg-night px-16 text-white lg:flex">
        <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#b9a4dc]"><FlaskConical className="h-4 w-4" />Synthetic demonstration workspace</p>
        <p className="mt-3 max-w-md text-sm leading-relaxed text-white/75">
          Seeded demo accounts share the password configured in <code className="rounded bg-white/10 px-1">DEMO_PASSWORD</code>
          {" "}(development default documented in the README). All demo data is simulated and labelled as such.
        </p>
        <ul className="mt-6 space-y-2 text-sm">
          {DEMO.map(([e, r]) => (
            <li key={e}>
              <button className="flex w-full max-w-md items-center justify-between rounded-md border border-white/10 px-3 py-2 text-left hover:bg-white/5" onClick={() => setEmail(e)}>
                <span>{r}</span><span className="text-white/50">{e}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return <Suspense><LoginForm /></Suspense>;
}
