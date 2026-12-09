"use client";

import { useEffect, useState } from "react";
import { CreditCard, Gauge } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { fetchBillingUsage } from "@/lib/api";
import type { BillingUsage } from "@/lib/types";

export default function BillingPage(): React.JSX.Element {
  const [usage, setUsage] = useState<BillingUsage | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchBillingUsage()
      .then((result) => {
        if (active) {
          setUsage(result);
          setError(null);
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load billing usage.");
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const usedPercent = usage
    ? Math.min((usage.tokens_used / usage.monthly_token_limit) * 100, 100)
    : 0;

  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <header>
        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-teal-300">
          Workspace plan
        </p>
        <h1 className="mt-2 text-3xl font-semibold">Billing & usage</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Token usage is counted from model-reported usage for the current calendar month.
        </p>
      </header>

      {error && (
        <p role="alert" className="rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300">
          {error}
        </p>
      )}

      {usage && (
        <>
          <Card className="border-white/10 bg-card/80">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Gauge size={18} className="text-teal-200" />
                {usage.plan} plan
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex items-end justify-between gap-4">
                <div>
                  <p className="text-3xl font-semibold">
                    {usage.tokens_used.toLocaleString()}
                    <span className="ml-2 text-sm font-normal text-muted-foreground">
                      tokens used
                    </span>
                  </p>
                  <p className="mt-2 text-sm text-muted-foreground">
                    {usage.tokens_remaining.toLocaleString()} remaining of{" "}
                    {usage.monthly_token_limit.toLocaleString()} this month
                  </p>
                </div>
                <p className="text-xs text-muted-foreground">
                  Period began {new Date(`${usage.period_start}T00:00:00`).toLocaleDateString()}
                </p>
              </div>
              <div
                role="progressbar"
                aria-label="Monthly token usage"
                aria-valuenow={Math.round(usedPercent)}
                aria-valuemin={0}
                aria-valuemax={100}
                className="mt-6 h-2 overflow-hidden rounded-full bg-white/10"
              >
                <div
                  className="h-full rounded-full bg-teal-300 transition-[width]"
                  style={{ width: `${usedPercent}%` }}
                />
              </div>
            </CardContent>
          </Card>

          <Card className="border-white/10 bg-card/80">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <CreditCard size={18} className="text-teal-200" />
                Need a higher limit?
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
              <p className="max-w-xl text-sm leading-6 text-muted-foreground">
                Subscription checkout is not enabled yet. Contact your workspace administrator
                to discuss plan options; no payment method is stored by this deployment.
              </p>
              <button
                type="button"
                disabled
                className="shrink-0 rounded-lg border border-white/10 px-4 py-2.5 text-sm text-muted-foreground disabled:cursor-not-allowed disabled:opacity-60"
              >
                Upgrade plan
              </button>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
