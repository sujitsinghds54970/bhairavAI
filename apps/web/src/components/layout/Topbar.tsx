"use client";

import { useEffect, useState } from "react";
import { Bell, Database, LogOut } from "lucide-react";
import { useRouter } from "next/navigation";

import { ErpConnectionModal } from "@/components/erp/ErpConnectionModal";
import { authFetch, fetchCurrentUser, fetchModelStatus, selectTenant } from "@/lib/api";
import type { CurrentUser, ModelStatus } from "@/lib/types";

export function Topbar(): React.JSX.Element {
  const router = useRouter();
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const [tenantError, setTenantError] = useState<string | null>(null);
  const [currentUser, setCurrentUser] = useState<CurrentUser | null>(null);
  const [activeTenantId, setActiveTenantId] = useState("");
  const [erpModalOpen, setErpModalOpen] = useState(false);
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [modelStatusError, setModelStatusError] = useState<string | null>(null);
  const [fallbackNotice, setFallbackNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let previousFallbackCount: number | null = null;
    let noticeTimer: number | undefined;
    const loadModelStatus = async (): Promise<void> => {
      try {
        const status = await fetchModelStatus();
        if (!active || status === null) return;
        if (
          previousFallbackCount !== null &&
          status.fallback_count > previousFallbackCount
        ) {
          const switchedModel =
            status.last_fallback_model ?? status.active_model ?? "another provider";
          setFallbackNotice(
            `Primary model unavailable. Switched to ${switchedModel}.`,
          );
          window.clearTimeout(noticeTimer);
          noticeTimer = window.setTimeout(() => setFallbackNotice(null), 8_000);
        }
        previousFallbackCount = status.fallback_count;
        setModelStatus(status);
        setModelStatusError(null);
      } catch (reason: unknown) {
        if (active) {
          setModelStatusError(
            reason instanceof Error ? reason.message : "Could not load model status.",
          );
        }
      }
    };
    void loadModelStatus();
    const modelStatusTimer = window.setInterval(() => void loadModelStatus(), 10_000);
    const loadUser = async (): Promise<void> => {
      try {
        let user = await fetchCurrentUser();
        const stored = window.sessionStorage.getItem("bhairav.activeTenant");
        const tenantId = user.tenants.some((tenant) => tenant.id === stored)
          ? stored ?? user.active_tenant_id
          : user.active_tenant_id;
        const tenantChanged = tenantId !== user.active_tenant_id;
        if (tenantChanged) {
          await selectTenant(tenantId);
          user = await fetchCurrentUser();
        }
        if (!active) return;
        setCurrentUser(user);
        setActiveTenantId(user.active_tenant_id);
        window.sessionStorage.setItem("bhairav.activeTenant", user.active_tenant_id);
        if (tenantChanged || user.active_tenant_id !== stored) {
          window.dispatchEvent(new Event("tenant-changed"));
        }
        setTenantError(null);
      } catch (reason: unknown) {
        if (!active) return;
        setCurrentUser(null);
        if (reason instanceof Error && reason.message === "Authentication required") {
          setTenantError(null);
          return;
        }
        setLogoutError("Could not load the current user or tenant access.");
        if (reason instanceof Error) setTenantError(reason.message);
      }
    };
    void loadUser();
    const handleTenantChange = (): void => {
      void loadUser();
    };
    window.addEventListener("tenant-changed", handleTenantChange);
    return () => {
      active = false;
      window.clearInterval(modelStatusTimer);
      window.clearTimeout(noticeTimer);
      window.removeEventListener("tenant-changed", handleTenantChange);
    };
  }, []);

  async function changeTenant(tenantId: string): Promise<void> {
    setTenantError(null);
    try {
      await selectTenant(tenantId);
      setActiveTenantId(tenantId);
      window.sessionStorage.setItem("bhairav.activeTenant", tenantId);
      window.dispatchEvent(new Event("tenant-changed"));
      router.refresh();
    } catch (reason: unknown) {
      setTenantError(reason instanceof Error ? reason.message : "Could not switch tenants.");
    }
  }

  async function logout(): Promise<void> {
    setLogoutError(null);
    try {
      const response = await authFetch("/logout", { method: "POST" });
      if (!response.ok) throw new Error("Could not sign out.");
      window.sessionStorage.removeItem("bhairav.activeTenant");
      router.replace("/login");
      router.refresh();
    } catch (reason: unknown) {
      setLogoutError(reason instanceof Error ? reason.message : "Could not sign out.");
    }
  }

  return (
    <header className="sticky top-0 z-10 flex h-[72px] items-center justify-between border-b border-border bg-background/75 px-5 backdrop-blur-xl md:px-8">
      <div className="md:pl-0">
        <p className="text-xs text-muted-foreground">Executive workspace</p>
        <p className="mt-0.5 text-sm font-medium">Command Center</p>
      </div>
      <div className="flex items-center gap-4">
        {currentUser && currentUser.tenants.length > 1 && (
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            <span className="hidden sm:inline">Tenant</span>
            <select
              aria-label="Active tenant"
              value={activeTenantId}
              onChange={(event) => void changeTenant(event.target.value)}
              className="max-w-40 rounded-md border border-border bg-black/30 px-2 py-1.5 text-xs text-foreground"
            >
              {currentUser.tenants.map((tenant) => (
                <option key={tenant.id} value={tenant.id}>{tenant.name}</option>
              ))}
            </select>
          </label>
        )}
        {currentUser?.role === "OWNER" && (
          <div className="hidden items-center gap-2 rounded-full border border-emerald-500/20 bg-emerald-500/[0.07] px-3 py-1.5 sm:flex">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
            <span className="text-xs text-emerald-300">
              System Status ·{" "}
              {modelStatus?.active_model ??
                modelStatus?.configured_primary?.model ??
                (modelStatusError ? "Unavailable" : "Loading")}
            </span>
          </div>
        )}
        <button
          type="button"
          onClick={() => setErpModalOpen(true)}
          aria-label="ERP Connection"
          title="ERP Connection"
          className="rounded-lg p-2 text-teal-200 hover:bg-teal-400/10 hover:text-teal-100"
        >
          <Database size={17} />
        </button>
        <button aria-label="Notifications" className="rounded-lg p-2 text-muted-foreground hover:bg-white/5">
          <Bell size={17} />
        </button>
        <button
          type="button"
          onClick={() => void logout()}
          aria-label="Sign out"
          title={logoutError ?? "Sign out"}
          className="flex items-center gap-2 rounded-full border border-border bg-white/[0.03] px-3 py-2 text-xs font-medium transition hover:bg-white/[0.08]"
        >
          <LogOut size={15} />
          <span>Sign out</span>
        </button>
      </div>
      {tenantError && (
        <p role="alert" className="absolute right-6 top-[72px] rounded-lg border border-red-500/20 bg-background p-2 text-xs text-red-300">
          {tenantError}
        </p>
      )}
      {modelStatusError && (
        <p
          role="status"
          className="absolute right-6 top-[104px] rounded-lg border border-amber-500/20 bg-background p-2 text-xs text-amber-200"
        >
          Model status unavailable: {modelStatusError}
        </p>
      )}
      {fallbackNotice && (
        <p
          role="status"
          className="absolute right-6 top-[104px] rounded-lg border border-amber-500/30 bg-background px-3 py-2 text-xs text-amber-100 shadow-lg"
        >
          {fallbackNotice}
        </p>
      )}
      <ErpConnectionModal
        open={erpModalOpen}
        canManage={currentUser?.role === "OWNER" || currentUser?.role === "ADMIN"}
        onClose={() => setErpModalOpen(false)}
      />
    </header>
  );
}
