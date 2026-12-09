"use client";

import { useCallback, useEffect, useState } from "react";
import { CheckCheck, RefreshCw } from "lucide-react";

import { ApprovalCard } from "@/components/approvals/ApprovalCard";
import { Button } from "@/components/ui/button";
import { fetchApprovals, fetchCurrentUser } from "@/lib/api";
import type { ApprovalRead, UserRole } from "@/lib/types";

export default function ApprovalsPage(): React.JSX.Element {
  const [approvals, setApprovals] = useState<ApprovalRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [role, setRole] = useState<UserRole | null>(null);

  const refresh = useCallback(async (): Promise<void> => {
    setLoading(true);
    setError(null);
    try {
      const [items, user] = await Promise.all([fetchApprovals("pending"), fetchCurrentUser()]);
      setApprovals(items);
      setRole(user.role);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not load approvals.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const handleTenantChange = (): void => {
      void refresh();
    };
    void refresh();
    window.addEventListener("tenant-changed", handleTenantChange);
    return () => window.removeEventListener("tenant-changed", handleTenantChange);
  }, [refresh]);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-[0.18em] text-teal-300">Human-in-the-loop</p>
          <h1 className="text-3xl font-semibold tracking-tight">Approvals Inbox</h1>
          <p className="mt-2 text-sm text-muted-foreground">Review proposed actions before Bhairav executes them.</p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void refresh()} disabled={loading}>
          <RefreshCw size={14} className={loading ? "animate-spin" : ""} /> Refresh
        </Button>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-red-500/20 bg-red-500/[0.06] p-4 text-sm text-red-300">
          {error}
          <p className="mt-2 text-xs text-red-200/70">Sign in to review approvals.</p>
        </div>
      )}
      {loading && <p className="py-12 text-center text-sm text-muted-foreground">Loading pending approvals…</p>}
      {!loading && !error && approvals.length === 0 && (
        <div className="rounded-xl border border-dashed border-border px-6 py-16 text-center">
          <span className="mx-auto mb-4 flex h-11 w-11 items-center justify-center rounded-full bg-emerald-500/10 text-emerald-300">
            <CheckCheck size={20} />
          </span>
          <h2 className="font-medium">You&apos;re all caught up</h2>
          <p className="mt-2 text-sm text-muted-foreground">No pending actions need your review.</p>
        </div>
      )}
      {!loading && approvals.length > 0 && (
        <div className="space-y-3">
          <p className="text-xs text-muted-foreground">{approvals.length} action{approvals.length === 1 ? "" : "s"} awaiting review</p>
          {approvals.map((approval) => (
            <ApprovalCard
              key={approval.id}
              approval={approval}
              canApprove={role === "OWNER" || role === "ADMIN"}
              onDecision={(updated) => setApprovals((current) => current.filter((item) => item.id !== updated.id))}
            />
          ))}
        </div>
      )}
    </div>
  );
}
