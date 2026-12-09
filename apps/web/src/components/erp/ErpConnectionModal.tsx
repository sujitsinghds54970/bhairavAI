"use client";

import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Clock3, X } from "lucide-react";

import {
  connectErpCredentials,
  fetchErpConnectionStatus,
  refreshErpToken,
  type ErpConnectionStatus,
} from "@/lib/api";

interface ErpConnectionModalProps {
  open: boolean;
  canManage: boolean;
  onClose: () => void;
}

function formatTime(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = seconds % 60;
  return `${minutes} min ${remainingSeconds.toString().padStart(2, "0")} sec`;
}

export function ErpConnectionModal({
  open,
  canManage,
  onClose,
}: ErpConnectionModalProps): React.JSX.Element | null {
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [status, setStatus] = useState<ErpConnectionStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [remainingSeconds, setRemainingSeconds] = useState(0);

  const refreshStatus = useCallback(async (): Promise<void> => {
    try {
      const current = await fetchErpConnectionStatus();
      setStatus(current);
      setRemainingSeconds(current.expires_in);
      setError(null);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not load ERP connection status.");
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void refreshStatus();
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (event.key === "Escape") onClose();
    };
    const handleTenantChange = (): void => void refreshStatus();
    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("tenant-changed", handleTenantChange);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("tenant-changed", handleTenantChange);
    };
  }, [open, onClose, refreshStatus]);

  useEffect(() => {
    if (!open || !status?.connected) return;
    const timer = window.setInterval(() => {
      setRemainingSeconds((seconds) => {
        if (seconds <= 1) {
          setStatus({ status: "disconnected", connected: false, expires_in: 0 });
          void refreshStatus();
          return 0;
        }
        return seconds - 1;
      });
    }, 1_000);
    return () => window.clearInterval(timer);
  }, [open, refreshStatus, status?.connected]);

  async function submit(event: React.FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const trimmedClientId = clientId.trim();
    if (!trimmedClientId || !clientSecret) {
      setError("Enter both the ERP Client ID and Client Secret.");
      return;
    }
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const connected = await connectErpCredentials(trimmedClientId, clientSecret);
      setClientId("");
      setClientSecret("");
      setStatus(connected);
      setRemainingSeconds(connected.expires_in);
      setSuccess("ERP credentials were encrypted and connected.");
      await refreshStatus();
    } catch (reason: unknown) {
      const message =
        reason instanceof Error
          ? reason.message
          : "Could not connect to ERP. Check the ERP OAuth endpoint and credentials.";
      console.error("ERP token connection failed:", message);
      setError(message);
    } finally {
      setBusy(false);
    }
  }

  async function refreshNow(): Promise<void> {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const refreshed = await refreshErpToken();
      setStatus(refreshed);
      setRemainingSeconds(refreshed.expires_in);
      setSuccess("ERP access token refreshed.");
    } catch (reason: unknown) {
      const message = reason instanceof Error ? reason.message : "Could not refresh the ERP token.";
      setError(message);
    } finally {
      setBusy(false);
    }
  }

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="erp-connection-title"
        className="w-full max-w-lg rounded-2xl border border-white/10 bg-slate-950 p-6 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="erp-connection-title" className="text-lg font-semibold">
              ERP Connection
            </h2>
            <p className="mt-1 text-sm text-muted-foreground">
              Connect a tenant-scoped Vaidyavihar AI Control Center token.
            </p>
          </div>
          <button
            type="button"
            aria-label="Close ERP connection"
            onClick={onClose}
            className="rounded-md p-1 text-muted-foreground hover:bg-white/10 hover:text-foreground"
          >
            <X size={18} />
          </button>
        </div>

        <div
          role="status"
          className={`mt-5 flex items-center gap-2 rounded-lg border p-3 text-sm ${
            status?.connected
              ? "border-emerald-500/25 bg-emerald-500/[0.07] text-emerald-200"
              : "border-white/10 bg-white/[0.03] text-muted-foreground"
          }`}
        >
          {status?.connected ? <CheckCircle2 size={17} /> : <Clock3 size={17} />}
          {status?.connected
            ? `Connected · Token valid for ${formatTime(remainingSeconds)}`
            : "Disconnected"}
        </div>

        {canManage && status?.connected && (
          <button
            type="button"
            disabled={busy}
            onClick={() => void refreshNow()}
            className="mt-3 w-full rounded-lg border border-white/15 px-4 py-2 text-sm font-medium hover:bg-white/5 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy ? "Refreshing…" : "Refresh Now"}
          </button>
        )}

        {canManage ? (
          <form onSubmit={(event) => void submit(event)} className="mt-5 space-y-3">
            <label htmlFor="erp-client-id" className="block text-sm font-medium">
              Client ID
            </label>
            <input
              id="erp-client-id"
              type="text"
              autoComplete="off"
              spellCheck={false}
              value={clientId}
              onChange={(event) => setClientId(event.target.value)}
              placeholder="ERP client ID"
              className="w-full rounded-lg border border-border bg-black/30 px-3 py-2.5 text-sm text-foreground outline-none focus:border-teal-400/50 focus:ring-2 focus:ring-teal-400/20"
            />
            <label htmlFor="erp-client-secret" className="block text-sm font-medium">
              Client Secret
            </label>
            <input
              id="erp-client-secret"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={clientSecret}
              onChange={(event) => setClientSecret(event.target.value)}
              placeholder="ERP client secret"
              className="w-full rounded-lg border border-border bg-black/30 px-3 py-2.5 text-sm text-foreground outline-none focus:border-teal-400/50 focus:ring-2 focus:ring-teal-400/20"
            />
            <button
              type="submit"
              disabled={busy || !clientId.trim() || !clientSecret}
              className="w-full rounded-lg bg-teal-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition-colors hover:bg-teal-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy ? "Connecting…" : "Connect to ERP"}
            </button>
          </form>
        ) : (
          <p className="mt-4 text-sm text-muted-foreground">
            Only an Owner or Admin can replace the ERP token.
          </p>
        )}

        <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
          Client credentials and OAuth tokens are encrypted in tenant-scoped Redis. Access tokens
          renew automatically before expiry. Never share credentials in Chat.
        </p>
        {error && (
          <p role="alert" className="mt-3 rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200">
            {error}
          </p>
        )}
        {success && (
          <p role="status" className="mt-3 rounded-lg border border-emerald-500/25 bg-emerald-500/[0.07] p-3 text-sm text-emerald-200">
            {success}
          </p>
        )}
      </section>
    </div>
  );
}
