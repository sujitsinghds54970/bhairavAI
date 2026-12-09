"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { LoaderCircle, ShieldCheck, Users } from "lucide-react";

import {
  fetchCurrentUser,
  fetchOwnerManagedUsers,
  setOwnerPhoneOtpRequired,
  type OwnerManagedUsersResponse,
} from "@/lib/api";

export default function OwnerUsersPage(): React.JSX.Element {
  const router = useRouter();
  const [data, setData] = useState<OwnerManagedUsersResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [savingPolicy, setSavingPolicy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchCurrentUser()
      .then(async (user) => {
        if (user.role !== "OWNER") {
          router.replace("/");
          throw new Error("Owner access is required to manage users.");
        }
        const result = await fetchOwnerManagedUsers();
        if (active) setData(result);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Could not load users.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  async function togglePhoneOtp(): Promise<void> {
    if (!data || savingPolicy) return;
    const required = !data.require_phone_otp;
    setError(null);
    setSavingPolicy(true);
    try {
      await setOwnerPhoneOtpRequired(required);
      setData({ ...data, require_phone_otp: required });
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not update the OTP policy.");
    } finally {
      setSavingPolicy(false);
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-64 items-center justify-center gap-3 text-muted-foreground">
        <LoaderCircle className="animate-spin" size={18} />
        Loading registered users…
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-5xl space-y-8">
      <header>
        <p className="flex items-center gap-2 text-sm font-medium text-primary">
          <ShieldCheck size={16} /> OWNER CONTROL PANEL
        </p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">User management</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Review public accounts and control phone verification for new signups.
        </p>
      </header>

      {error && (
        <p role="alert" className="rounded-xl border border-red-400/30 bg-red-400/10 p-4 text-sm text-red-200">
          {error}
        </p>
      )}

      <section className="flex flex-col justify-between gap-4 rounded-2xl border border-border bg-card/60 p-5 sm:flex-row sm:items-center sm:p-7">
        <div>
          <h2 className="font-semibold">Require phone OTP for new accounts</h2>
          <p className="mt-1 max-w-2xl text-sm leading-6 text-muted-foreground">
            When enabled, new phone signups must verify a one-time code before their account is
            created. Live delivery requires Twilio configuration.
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={data?.require_phone_otp ?? false}
          disabled={!data || savingPolicy}
          onClick={() => void togglePhoneOtp()}
          className="inline-flex min-w-32 items-center justify-center gap-2 rounded-xl border border-border px-4 py-2.5 text-sm font-medium transition hover:border-primary disabled:opacity-60"
        >
          {savingPolicy ? <LoaderCircle className="animate-spin" size={16} /> : null}
          {data?.require_phone_otp ? "Enabled" : "Disabled"}
        </button>
      </section>

      <section className="space-y-4 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
        <h2 className="flex items-center gap-2 font-semibold">
          <Users size={18} className="text-primary" />
          Registered public users ({data?.users.length ?? 0})
        </h2>
        {data?.users.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-border text-xs text-muted-foreground">
                  <th className="px-3 py-3 font-medium">User</th>
                  <th className="px-3 py-3 font-medium">Signup method</th>
                  <th className="px-3 py-3 font-medium">Joined</th>
                  <th className="px-3 py-3 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {data.users.map((user) => (
                  <tr key={user.user_id} className="border-b border-border/70 last:border-0">
                    <td className="px-3 py-3">
                      <span className="block font-medium">{user.username || user.full_name}</span>
                      <span className="text-xs text-muted-foreground">
                        {user.email || user.phone_number || "No contact"}
                      </span>
                    </td>
                    <td className="px-3 py-3 capitalize">{user.signup_method}</td>
                    <td className="px-3 py-3 text-muted-foreground">
                      {new Date(user.created_at).toLocaleDateString()}
                    </td>
                    <td className="px-3 py-3">{user.is_active ? "Active" : "Inactive"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">No public accounts have signed up yet.</p>
        )}
      </section>
    </div>
  );
}
