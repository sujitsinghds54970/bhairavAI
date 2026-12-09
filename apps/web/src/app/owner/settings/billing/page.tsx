"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, LoaderCircle, Pencil, Plus, Trash2 } from "lucide-react";

import {
  deactivateOwnerSubscriptionPlan,
  fetchCurrentUser,
  fetchOwnerSubscriptionPlans,
  saveOwnerSubscriptionPlan,
} from "@/lib/api";
import type { SubscriptionPlan } from "@/lib/types";

interface PlanDraft {
  name: string;
  description: string;
  price: string;
  currency: string;
  billingInterval: "month" | "year";
  features: string;
  stripePriceId: string;
  isActive: boolean;
}

const EMPTY_DRAFT: PlanDraft = {
  name: "",
  description: "",
  price: "0",
  currency: "usd",
  billingInterval: "month",
  features: "",
  stripePriceId: "",
  isActive: true,
};

function draftFromPlan(plan: SubscriptionPlan): PlanDraft {
  return {
    name: plan.name,
    description: plan.description ?? "",
    price: (plan.price_cents / 100).toFixed(2),
    currency: plan.currency,
    billingInterval: plan.billing_interval,
    features: plan.features.join("\n"),
    stripePriceId: plan.stripe_price_id ?? "",
    isActive: plan.is_active,
  };
}

export default function OwnerBillingSettingsPage(): React.JSX.Element {
  const router = useRouter();
  const [plans, setPlans] = useState<SubscriptionPlan[]>([]);
  const [draft, setDraft] = useState<PlanDraft>(EMPTY_DRAFT);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchCurrentUser()
      .then(async (user) => {
        if (user.role !== "OWNER") {
          router.replace("/");
          throw new Error("Owner access is required to manage subscription plans.");
        }
        const currentPlans = await fetchOwnerSubscriptionPlans();
        if (active) setPlans(currentPlans);
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load subscription plans.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  function resetForm(): void {
    setDraft(EMPTY_DRAFT);
    setEditingId(null);
  }

  async function savePlan(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (saving) return;
    setError(null);
    setNotice(null);
    const price = Number(draft.price);
    if (!Number.isFinite(price) || price < 0 || price > 1_000_000) {
      setError("Enter a valid plan price between 0 and 1,000,000.");
      return;
    }
    if (price > 0 && !draft.stripePriceId.trim()) {
      setError("Paid plans require a Price ID created in your Stripe Dashboard.");
      return;
    }
    setSaving(true);
    try {
      const savedPlan = await saveOwnerSubscriptionPlan(
        {
          name: draft.name.trim(),
          description: draft.description.trim() || null,
          price_cents: Math.round(price * 100),
          currency: draft.currency.trim().toLowerCase(),
          billing_interval: draft.billingInterval,
          features: draft.features.split("\n").map((feature) => feature.trim()).filter(Boolean),
          stripe_price_id: price > 0 ? draft.stripePriceId.trim() : null,
          is_active: draft.isActive,
        },
        editingId ?? undefined,
      );
      setPlans((current) => {
        const hasCurrent = current.some((plan) => plan.id === savedPlan.id);
        return hasCurrent
          ? current.map((plan) => plan.id === savedPlan.id ? savedPlan : plan)
          : [...current, savedPlan].sort((left, right) => left.price_cents - right.price_cents);
      });
      setNotice(`${savedPlan.name} plan saved.`);
      resetForm();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not save this plan.");
    } finally {
      setSaving(false);
    }
  }

  async function deactivatePlan(plan: SubscriptionPlan): Promise<void> {
    if (!window.confirm(`Remove ${plan.name} from the public plan list?`)) return;
    setError(null);
    setNotice(null);
    try {
      await deactivateOwnerSubscriptionPlan(plan.id);
      setPlans((current) =>
        current.map((item) => item.id === plan.id ? { ...item, is_active: false } : item),
      );
      setNotice(`${plan.name} is no longer available for new subscriptions.`);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not remove this plan.");
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-64 items-center justify-center gap-3 text-muted-foreground">
        <LoaderCircle className="animate-spin" size={18} />
        Loading plans…
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-5xl space-y-8">
      <header>
        <p className="text-sm font-medium uppercase tracking-wider text-primary">Owner billing</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">Subscription plans</h1>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-muted-foreground">
          Define the plans public users can choose. Create and activate matching recurring
          Prices in Stripe first; Bhairav uses Stripe-hosted Checkout and never stores bank details.
        </p>
      </header>

      {error && <p role="alert" className="rounded-xl border border-red-400/30 bg-red-400/10 p-4 text-sm text-red-200">{error}</p>}
      {notice && <p role="status" className="flex items-center gap-2 rounded-xl border border-emerald-400/30 bg-emerald-400/10 p-4 text-sm text-emerald-200"><Check size={16} />{notice}</p>}

      <section className="space-y-4">
        <h2 className="text-lg font-semibold">Current plans</h2>
        {plans.length === 0 ? (
          <p className="rounded-xl border border-border p-5 text-sm text-muted-foreground">
            No plans configured yet. Add a free tier or connect a Stripe recurring Price.
          </p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {plans.map((plan) => (
              <article key={plan.id} className="rounded-2xl border border-border bg-card/60 p-5">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <h3 className="font-semibold">{plan.name}</h3>
                    <p className="mt-1 text-xl font-semibold">
                      {new Intl.NumberFormat(undefined, {
                        style: "currency",
                        currency: plan.currency.toUpperCase(),
                      }).format(plan.price_cents / 100)}
                      <span className="text-sm font-normal text-muted-foreground">
                        {" "}/ {plan.billing_interval}
                      </span>
                    </p>
                    {plan.description && <p className="mt-2 text-sm text-muted-foreground">{plan.description}</p>}
                  </div>
                  <span className={`rounded-full px-2.5 py-1 text-xs ${plan.is_active ? "bg-emerald-400/10 text-emerald-200" : "bg-white/10 text-muted-foreground"}`}>
                    {plan.is_active ? "Active" : "Hidden"}
                  </span>
                </div>
                {plan.features.length > 0 && (
                  <ul className="mt-4 list-inside list-disc space-y-1 text-sm text-muted-foreground">
                    {plan.features.map((feature) => <li key={feature}>{feature}</li>)}
                  </ul>
                )}
                <div className="mt-4 flex gap-2 border-t border-border pt-4">
                  <button
                    type="button"
                    onClick={() => {
                      setDraft(draftFromPlan(plan));
                      setEditingId(plan.id);
                      setNotice(null);
                    }}
                    className="inline-flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm hover:bg-white/5"
                  >
                    <Pencil size={14} /> Edit
                  </button>
                  {plan.is_active && (
                    <button
                      type="button"
                      onClick={() => void deactivatePlan(plan)}
                      className="inline-flex items-center gap-2 rounded-lg border border-red-400/20 px-3 py-2 text-sm text-red-200 hover:bg-red-400/10"
                    >
                      <Trash2 size={14} /> Remove
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <form onSubmit={(event) => void savePlan(event)} className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
        <div className="flex items-center gap-2 font-semibold">
          {editingId ? <Pencil size={17} /> : <Plus size={17} />}
          {editingId ? "Edit plan" : "Create a plan"}
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="space-y-2 text-sm">
            <span>Plan name</span>
            <input required maxLength={100} value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5" />
          </label>
          <label className="space-y-2 text-sm">
            <span>Price</span>
            <input required type="number" min="0" max="1000000" step="0.01" value={draft.price} onChange={(event) => setDraft({ ...draft, price: event.target.value })} className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5" />
          </label>
          <label className="space-y-2 text-sm">
            <span>Currency (ISO 4217)</span>
            <input required minLength={3} maxLength={3} value={draft.currency} onChange={(event) => setDraft({ ...draft, currency: event.target.value })} className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5" />
          </label>
          <label className="space-y-2 text-sm">
            <span>Billing interval</span>
            <select value={draft.billingInterval} onChange={(event) => setDraft({ ...draft, billingInterval: event.target.value as "month" | "year" })} className="w-full rounded-xl border border-border bg-slate-950 px-3 py-2.5">
              <option value="month">Monthly</option>
              <option value="year">Yearly</option>
            </select>
          </label>
        </div>
        <label className="block space-y-2 text-sm">
          <span>Description</span>
          <textarea maxLength={500} rows={2} value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5" />
        </label>
        <label className="block space-y-2 text-sm">
          <span>Features (one per line)</span>
          <textarea maxLength={3200} rows={4} value={draft.features} onChange={(event) => setDraft({ ...draft, features: event.target.value })} className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5" />
        </label>
        {Number(draft.price) > 0 && (
          <label className="block space-y-2 text-sm">
            <span>Stripe recurring Price ID</span>
            <input required pattern="price_[A-Za-z0-9]+" value={draft.stripePriceId} onChange={(event) => setDraft({ ...draft, stripePriceId: event.target.value })} placeholder="price_…" className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5" />
            <span className="block text-xs text-muted-foreground">Create this Price in Stripe Dashboard and match the amount, currency, and interval above.</span>
          </label>
        )}
        <label className="flex items-center gap-3 text-sm">
          <input type="checkbox" checked={draft.isActive} onChange={(event) => setDraft({ ...draft, isActive: event.target.checked })} />
          Show this plan to public users
        </label>
        <div className="flex flex-wrap gap-3">
          <button type="submit" disabled={saving} className="inline-flex items-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-sm font-medium text-[color:var(--brand-primary-foreground)] disabled:opacity-50">
            {saving ? <LoaderCircle className="animate-spin" size={16} /> : <Check size={16} />}
            {saving ? "Saving…" : editingId ? "Save changes" : "Create plan"}
          </button>
          {editingId && <button type="button" onClick={resetForm} className="rounded-xl border border-border px-4 py-2.5 text-sm">Cancel</button>}
        </div>
      </form>
    </div>
  );
}
