"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { authFetch, responseError } from "@/lib/api";

function isAdminResponse(value: unknown): boolean {
  return (
    typeof value === "object" &&
    value !== null &&
    "is_saas_admin" in value &&
    value.is_saas_admin === true
  );
}

export default function SignupPage(): React.JSX.Element {
  const router = useRouter();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await authFetch("/signup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ full_name: fullName, email, password }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const result: unknown = await response.json();
      router.replace(isAdminResponse(result) ? "/saas-admin" : "/");
      router.refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not create your account.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-[calc(100vh-4rem)] max-w-md items-center justify-center">
      <Card className="w-full border-white/10 bg-card/90 shadow-2xl shadow-black/30">
        <CardHeader className="text-center">
          <Link href="/landing" className="text-xs font-semibold uppercase tracking-[0.2em] text-teal-200">
            Bhairav
          </Link>
          <h1 className="mt-3 text-2xl font-semibold">Create your workspace</h1>
          <p className="text-sm text-muted-foreground">
            Your account starts in a private, isolated tenant.
          </p>
        </CardHeader>
        <CardContent>
          <form onSubmit={(event) => void submit(event)} className="space-y-4">
            <div>
              <label htmlFor="signup-name" className="mb-2 block text-xs font-medium text-muted-foreground">
                Full name
              </label>
              <Input
                id="signup-name"
                autoComplete="name"
                value={fullName}
                onChange={(event) => setFullName(event.target.value)}
                required
              />
            </div>
            <div>
              <label htmlFor="signup-email" className="mb-2 block text-xs font-medium text-muted-foreground">
                Email
              </label>
              <Input
                id="signup-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
            </div>
            <div>
              <label htmlFor="signup-password" className="mb-2 block text-xs font-medium text-muted-foreground">
                Password
              </label>
              <Input
                id="signup-password"
                type="password"
                autoComplete="new-password"
                minLength={12}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
              <p className="mt-1 text-[11px] text-muted-foreground">
                Use at least 12 characters.
              </p>
            </div>
            <Button className="w-full" type="submit" disabled={busy}>
              {busy ? "Creating workspace…" : "Create account"}
            </Button>
          </form>
          {error && (
            <p role="alert" className="mt-4 rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300">
              {error}
            </p>
          )}
          <p className="mt-5 text-center text-xs text-muted-foreground">
            Already registered? <Link href="/public-login" className="text-teal-200 hover:underline">Sign in</Link>
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
