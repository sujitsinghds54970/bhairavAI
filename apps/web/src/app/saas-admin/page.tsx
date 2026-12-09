"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { apiFetch, authFetch, responseError } from "@/lib/api";

export default function SaasAdminPage(): React.JSX.Element {
  const [tenantCount, setTenantCount] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void apiFetch("/api/v1/saas-admin/overview", { cache: "no-store" }, false, false)
      .then(async (response) => {
        if (!response.ok) throw new Error(await responseError(response));
        const result: unknown = await response.json();
        if (
          typeof result !== "object" ||
          result === null ||
          !("tenant_count" in result) ||
          typeof result.tenant_count !== "number"
        ) {
          throw new Error("The SaaS admin API returned an unexpected response.");
        }
        if (active) setTenantCount(result.tenant_count);
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load platform overview.");
        }
      });
    return () => {
      active = false;
    };
  }, []);

  async function logout(): Promise<void> {
    const response = await authFetch("/logout", { method: "POST" });
    if (!response.ok) {
      setError(await responseError(response));
      return;
    }
    window.location.assign("/login");
  }

  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <header className="flex items-start justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-teal-300">
            SaaS platform
          </p>
          <h1 className="mt-2 text-3xl font-semibold">Administrator overview</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Platform administration is isolated from tenant conversations and user records.
          </p>
        </div>
        <Button type="button" variant="outline" onClick={() => void logout()}>
          Sign out
        </Button>
      </header>
      {error && (
        <p role="alert" className="rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300">
          {error}
        </p>
      )}
      <Card className="border-white/10 bg-card/80">
        <CardHeader>
          <CardTitle className="text-base">Platform tenants</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-4xl font-semibold">{tenantCount?.toLocaleString() ?? "—"}</p>
          <p className="mt-2 text-sm text-muted-foreground">
            Aggregate count only. This panel has no tenant-content access.
          </p>
        </CardContent>
      </Card>
      <Link href="/landing" className="text-sm text-teal-200 hover:underline">
        Public site
      </Link>
    </div>
  );
}
