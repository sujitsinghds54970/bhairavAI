"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";

import { apiFetch, responseError } from "@/lib/api";

interface PublicUser {
  id: string;
  email: string;
  signup_date: string;
  tokens_used: number;
  plan: string;
  subscription_status: string;
}

interface Subscription {
  user_id: string;
  email: string;
  plan: string;
  status: string;
  stripe_subscription_id: string;
  current_period_end: string | null;
}

interface Promotion {
  content: string;
  target_url: string;
  is_active: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function parseUsers(value: unknown): PublicUser[] {
  if (!Array.isArray(value)) throw new Error("The users response was invalid.");
  return value.map((item) => {
    if (
      !isRecord(item) ||
      typeof item.id !== "string" ||
      typeof item.email !== "string" ||
      typeof item.signup_date !== "string" ||
      typeof item.tokens_used !== "number" ||
      typeof item.plan !== "string" ||
      typeof item.subscription_status !== "string"
    ) {
      throw new Error("The users response contained an invalid record.");
    }
    return {
      id: item.id,
      email: item.email,
      signup_date: item.signup_date,
      tokens_used: item.tokens_used,
      plan: item.plan,
      subscription_status: item.subscription_status,
    };
  });
}

function parseSubscriptions(value: unknown): Subscription[] {
  if (!Array.isArray(value)) throw new Error("The subscriptions response was invalid.");
  return value.map((item) => {
    if (
      !isRecord(item) ||
      typeof item.user_id !== "string" ||
      typeof item.email !== "string" ||
      typeof item.plan !== "string" ||
      typeof item.status !== "string" ||
      typeof item.stripe_subscription_id !== "string" ||
      !(typeof item.current_period_end === "string" || item.current_period_end === null)
    ) {
      throw new Error("The subscriptions response contained an invalid record.");
    }
    return {
      user_id: item.user_id,
      email: item.email,
      plan: item.plan,
      status: item.status,
      stripe_subscription_id: item.stripe_subscription_id,
      current_period_end: item.current_period_end,
    };
  });
}

function parsePromotion(value: unknown): Promotion {
  if (value === null) return { content: "", target_url: "", is_active: false };
  if (
    !isRecord(value) ||
    typeof value.content !== "string" ||
    typeof value.target_url !== "string" ||
    typeof value.is_active !== "boolean"
  ) {
    throw new Error("The promotion response was invalid.");
  }
  return {
    content: value.content,
    target_url: value.target_url,
    is_active: value.is_active,
  };
}

export default function AdminPage(): React.JSX.Element {
  const [users, setUsers] = useState<PublicUser[]>([]);
  const [subscriptions, setSubscriptions] = useState<Subscription[]>([]);
  const [promotion, setPromotion] = useState<Promotion>({
    content: "",
    target_url: "",
    is_active: false,
  });
  const [loading, setLoading] = useState(true);
  const [savingPromotion, setSavingPromotion] = useState(false);
  const [savingUserId, setSavingUserId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void Promise.all([
      apiFetch("/api/v1/admin/users", { cache: "no-store" }),
      apiFetch("/api/v1/admin/subscriptions", { cache: "no-store" }),
      apiFetch("/api/v1/admin/ads", { cache: "no-store" }),
    ])
      .then(async ([usersResponse, subscriptionsResponse, promotionResponse]) => {
        for (const response of [usersResponse, subscriptionsResponse, promotionResponse]) {
          if (!response.ok) throw new Error(await responseError(response));
        }
        const [userData, subscriptionData, promotionData]: unknown[] = await Promise.all([
          usersResponse.json(),
          subscriptionsResponse.json(),
          promotionResponse.json(),
        ]);
        if (active) {
          setUsers(parseUsers(userData));
          setSubscriptions(parseSubscriptions(subscriptionData));
          setPromotion(parsePromotion(promotionData));
        }
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Could not load admin data.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function changePlan(userId: string, plan: string): Promise<void> {
    setSavingUserId(userId);
    setError(null);
    setNotice(null);
    try {
      const response = await apiFetch(`/api/v1/admin/subscriptions/${userId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ plan }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const [usersResponse, subscriptionsResponse] = await Promise.all([
        apiFetch("/api/v1/admin/users", { cache: "no-store" }),
        apiFetch("/api/v1/admin/subscriptions", { cache: "no-store" }),
      ]);
      if (!usersResponse.ok) throw new Error(await responseError(usersResponse));
      if (!subscriptionsResponse.ok) throw new Error(await responseError(subscriptionsResponse));
      setUsers(parseUsers(await usersResponse.json()));
      setSubscriptions(parseSubscriptions(await subscriptionsResponse.json()));
      setNotice("Subscription plan updated.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not update the subscription.");
    } finally {
      setSavingUserId(null);
    }
  }

  async function savePromotion(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setSavingPromotion(true);
    setError(null);
    setNotice(null);
    try {
      const response = await apiFetch("/api/v1/admin/ads", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(promotion),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const updated: unknown = await response.json();
      setPromotion(parsePromotion(updated));
      setNotice("Promotion settings saved.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not save the promotion.");
    } finally {
      setSavingPromotion(false);
    }
  }

  return (
    <main className="min-h-screen bg-slate-950 px-5 py-10 text-slate-50 sm:px-8">
      <div className="mx-auto max-w-7xl space-y-8">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-white/10 pb-6">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.25em] text-teal-300">Owner</p>
            <h1 className="mt-2 text-3xl font-semibold">Public accounts and monetization</h1>
          </div>
          <Link href="/dashboard" className="rounded-lg border border-white/15 px-4 py-2 text-sm hover:bg-white/5">
            Command Center
          </Link>
        </header>

        {error ? <p role="alert" className="rounded-lg border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-200">{error}</p> : null}
        {notice ? <p role="status" className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-4 text-sm text-emerald-200">{notice}</p> : null}
        {loading ? <p className="text-slate-300">Loading owner data…</p> : null}

        <section className="space-y-4">
          <h2 className="text-xl font-semibold">Public users</h2>
          <div className="overflow-x-auto rounded-xl border border-white/10">
            <table className="w-full min-w-[700px] text-left text-sm">
              <thead className="bg-white/5 text-slate-300">
                <tr>
                  <th className="px-4 py-3">Email</th>
                  <th className="px-4 py-3">Signed up</th>
                  <th className="px-4 py-3">Token usage</th>
                  <th className="px-4 py-3">Plan</th>
                  <th className="px-4 py-3">Subscription</th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => (
                  <tr key={user.id} className="border-t border-white/10">
                    <td className="px-4 py-3">{user.email}</td>
                    <td className="px-4 py-3">{new Date(user.signup_date).toLocaleDateString()}</td>
                    <td className="px-4 py-3">{user.tokens_used.toLocaleString()}</td>
                    <td className="px-4 py-3 capitalize">{user.plan}</td>
                    <td className="px-4 py-3">{user.subscription_status}</td>
                  </tr>
                ))}
                {!loading && users.length === 0 ? (
                  <tr><td colSpan={5} className="px-4 py-8 text-center text-slate-400">No public accounts yet.</td></tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </section>

        <section className="space-y-4">
          <h2 className="text-xl font-semibold">Subscriptions</h2>
          <div className="overflow-x-auto rounded-xl border border-white/10">
            <table className="w-full min-w-[700px] text-left text-sm">
              <thead className="bg-white/5 text-slate-300">
                <tr>
                  <th className="px-4 py-3">User</th>
                  <th className="px-4 py-3">Stripe status</th>
                  <th className="px-4 py-3">Period end</th>
                  <th className="px-4 py-3">Change plan</th>
                </tr>
              </thead>
              <tbody>
                {subscriptions.map((subscription) => (
                  <tr key={subscription.user_id} className="border-t border-white/10">
                    <td className="px-4 py-3">{subscription.email}</td>
                    <td className="px-4 py-3">{subscription.plan} / {subscription.status}</td>
                    <td className="px-4 py-3">
                      {subscription.current_period_end
                        ? new Date(subscription.current_period_end).toLocaleDateString()
                        : "—"}
                    </td>
                    <td className="px-4 py-3">
                      <select
                        aria-label={`Plan for ${subscription.email}`}
                        value={subscription.plan}
                        disabled={savingUserId === subscription.user_id}
                        onChange={(event) => void changePlan(subscription.user_id, event.target.value)}
                        className="rounded-lg border border-white/15 bg-slate-900 px-3 py-2"
                      >
                        <option value="free">Free</option>
                        <option value="pro">Pro</option>
                      </select>
                    </td>
                  </tr>
                ))}
                {!loading && subscriptions.length === 0 ? (
                  <tr><td colSpan={4} className="px-4 py-8 text-center text-slate-400">No subscriptions yet.</td></tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </section>

        <section className="max-w-3xl space-y-4">
          <h2 className="text-xl font-semibold">Promoted message</h2>
          <form onSubmit={(event) => void savePromotion(event)} className="space-y-4 rounded-xl border border-white/10 bg-white/[0.03] p-5">
            <label className="block space-y-2 text-sm">
              <span>Banner message</span>
              <textarea
                value={promotion.content}
                onChange={(event) => setPromotion((current) => ({ ...current, content: event.target.value }))}
                maxLength={500}
                required={promotion.is_active}
                rows={3}
                className="w-full rounded-lg border border-white/15 bg-slate-900 px-3 py-2"
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span>Destination URL (optional, HTTPS)</span>
              <input
                type="url"
                value={promotion.target_url}
                onChange={(event) => setPromotion((current) => ({ ...current, target_url: event.target.value }))}
                className="w-full rounded-lg border border-white/15 bg-slate-900 px-3 py-2"
              />
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={promotion.is_active}
                onChange={(event) => setPromotion((current) => ({ ...current, is_active: event.target.checked }))}
              />
              Show on the public landing page
            </label>
            <button
              type="submit"
              disabled={savingPromotion}
              className="rounded-lg bg-teal-300 px-4 py-2 text-sm font-semibold text-slate-950 disabled:opacity-50"
            >
              {savingPromotion ? "Saving…" : "Save promotion"}
            </button>
          </form>
        </section>
      </div>
    </main>
  );
}
