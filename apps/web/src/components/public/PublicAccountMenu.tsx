"use client";

import { useState } from "react";
import Link from "next/link";
import { signOut } from "next-auth/react";
import { ArrowUpRight, Ellipsis, LogOut, Settings2, UserRound } from "lucide-react";
import { useRouter } from "next/navigation";

import { authFetch } from "@/lib/api";

interface PublicAccountMenuProps {
  account: { name: string; email: string | null } | null;
  onUpgrade?: () => void;
  placement?: "up" | "down";
}

export function PublicAccountMenu({
  account,
  onUpgrade,
  placement = "up",
}: PublicAccountMenuProps): React.JSX.Element {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function logout(): Promise<void> {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const response = await authFetch("/logout", { method: "POST" });
      if (!response.ok) throw new Error("Could not sign out. Please try again.");
      await signOut({ redirect: false });
      window.sessionStorage.removeItem("bhairav.activeTenant");
      router.replace("/public-login");
      router.refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not sign out.");
    } finally {
      setBusy(false);
    }
  }

  const menuPlacement = placement === "up"
    ? "bottom-full left-0 mb-2"
    : "top-full right-0 mt-2";

  return (
    <details className="group relative">
      <summary
        aria-label={account ? "Account menu" : "Sign-in options"}
        className="flex max-w-40 cursor-pointer list-none items-center gap-2 rounded-xl border border-white/10 bg-white/[0.035] p-2.5 text-left transition hover:bg-white/[0.08] sm:max-w-56 [&::-webkit-details-marker]:hidden"
      >
        {account ? (
          <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-primary/20 text-xs font-semibold text-primary">
            {account.name.trim().slice(0, 1).toUpperCase() || "U"}
          </span>
        ) : null}
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">
            {account?.name || "Your account"}
          </span>
          <span className="block truncate text-xs text-muted-foreground">
            {account?.email || (account ? "Public account" : "Guest")}
          </span>
        </span>
        <Ellipsis size={18} className="shrink-0 text-muted-foreground" />
      </summary>
      <div
        className={`absolute ${menuPlacement} z-30 w-64 max-w-[calc(100vw-2rem)] rounded-xl border border-white/10 bg-slate-900 p-2 shadow-2xl`}
      >
        {account ? (
          <>
            <Link
              href="/public-account"
              onClick={(event) => {
                const details = event.currentTarget.closest("details");
                details?.removeAttribute("open");
              }}
              className="flex items-center gap-2 rounded-lg px-3 py-2.5 text-sm transition hover:bg-white/[0.07]"
            >
              <UserRound size={16} />
              Profile & Settings
            </Link>
            <Link
              href="/public-account/preferences"
              onClick={(event) => {
                event.currentTarget.closest("details")?.removeAttribute("open");
              }}
              className="flex items-center gap-2 rounded-lg px-3 py-2.5 text-sm transition hover:bg-white/[0.07]"
            >
              <Settings2 size={16} />
              Chat preferences
            </Link>
            {onUpgrade ? (
              <button
                type="button"
                onClick={(event) => {
                  event.currentTarget.closest("details")?.removeAttribute("open");
                  onUpgrade();
                }}
                className="flex w-full items-center gap-2 rounded-lg px-3 py-2.5 text-left text-sm text-teal-100 transition hover:bg-teal-300/[0.08]"
              >
                <ArrowUpRight size={16} />
                Upgrade to Pro
              </button>
            ) : null}
            <button
              type="button"
              disabled={busy}
              onClick={() => void logout()}
              className="flex w-full items-center gap-2 rounded-lg px-3 py-2.5 text-left text-sm text-red-200 transition hover:bg-red-400/10 disabled:opacity-50"
            >
              <LogOut size={16} />
              {busy ? "Signing out…" : "Sign out"}
            </button>
          </>
        ) : (
          <Link
            href="/public-login"
            className="block rounded-lg px-3 py-2.5 text-sm transition hover:bg-white/[0.07]"
          >
            Sign in or create an account
          </Link>
        )}
        {error ? (
          <p role="alert" className="px-3 py-2 text-xs text-red-200">
            {error}
          </p>
        ) : null}
      </div>
    </details>
  );
}
