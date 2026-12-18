"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Logo } from "@/components/layout/logo";
import { Button, ErrorState, Field, inputCls } from "@/components/ui/primitives";
import { api, tokenStore } from "@/lib/api";

export default function RegisterPage() {
  const router = useRouter();
  const [form, setForm] = useState({ full_name: "", email: "", password: "", organization_name: "" });
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const upd = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const r = await api<{ access_token: string }>("/auth/register", { body: { ...form, organization_name: form.organization_name || null } });
      tokenStore.set(r.access_token);
      router.replace("/onboarding");
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-6">
      <div className="w-full max-w-md">
        <Link href="/" className="mb-8 flex items-center gap-2"><Logo className="h-7 w-7" /><span className="font-semibold">OneHealth Sentinel</span></Link>
        <h1 className="text-2xl font-semibold tracking-tight">Create a workspace</h1>
        <p className="mt-1 text-sm text-muted">You become the administrator of a new, empty organisation. Colleagues are added from Settings.</p>
        <form onSubmit={submit} className="mt-6 space-y-4">
          <Field label="Full name"><input className={inputCls} required minLength={2} value={form.full_name} onChange={upd("full_name")} /></Field>
          <Field label="Work email"><input className={inputCls} type="email" required value={form.email} onChange={upd("email")} /></Field>
          <Field label="Password" hint="At least 10 characters."><input className={inputCls} type="password" required minLength={10} value={form.password} onChange={upd("password")} /></Field>
          <Field label="Organisation name (optional)"><input className={inputCls} value={form.organization_name} onChange={upd("organization_name")} /></Field>
          {!!error && <ErrorState error={error} />}
          <Button variant="primary" type="submit" loading={loading} className="w-full">Create workspace</Button>
          <p className="text-xs text-muted">Already registered? <Link href="/login" className="font-medium text-accent hover:underline">Sign in</Link></p>
        </form>
      </div>
    </div>
  );
}
