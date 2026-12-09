"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { signIn } from "next-auth/react";
import { ArrowRight, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { BrandLogo } from "@/components/layout/BrandLogo";
import { fetchPublicBranding, type PublicBranding } from "@/lib/api";

interface Promotion {
  content: string;
  target_url: string;
  video_url?: string | null;
}

function isPromotion(value: unknown): value is Promotion {
  return (
    typeof value === "object" &&
    value !== null &&
    "content" in value &&
    typeof value.content === "string" &&
    "target_url" in value &&
    typeof value.target_url === "string" &&
    (!("video_url" in value) ||
      typeof value.video_url === "string" ||
      value.video_url === null)
  );
}

export function PublicLanding(): React.JSX.Element {
  const router = useRouter();
  const [prompt, setPrompt] = useState("");
  const [promotion, setPromotion] = useState<Promotion | null>(null);
  const [branding, setBranding] = useState<PublicBranding | null>(null);

  useEffect(() => {
    let active = true;
    const loadBranding = (): void => {
      void fetchPublicBranding()
        .then((current) => {
          if (active) setBranding(current);
        })
        .catch((reason: unknown) => {
          console.error("Could not load public branding.", reason);
        });
    };
    loadBranding();
    window.addEventListener("brand-settings-updated", loadBranding);
    return () => {
      active = false;
      window.removeEventListener("brand-settings-updated", loadBranding);
    };
  }, []);

  useEffect(() => {
    let active = true;
    void Promise.all([
      fetch("/api/v1/public/ads", { cache: "no-store", credentials: "include" }),
      fetch("/api/v1/billing/usage", { cache: "no-store", credentials: "include" }),
    ])
      .then(async ([adResponse, usageResponse]) => {
        if (!adResponse.ok) throw new Error(`Promotion request failed (HTTP ${adResponse.status}).`);
        if (usageResponse.ok) {
          const usage: unknown = await usageResponse.json();
          if (
            typeof usage === "object" &&
            usage !== null &&
            "plan" in usage &&
            typeof usage.plan === "string" &&
            usage.plan.toLowerCase() === "pro"
          ) {
            if (active) setPromotion(null);
            return;
          }
        } else if (usageResponse.status !== 401 && usageResponse.status !== 403) {
          throw new Error(`Could not check the current plan (HTTP ${usageResponse.status}).`);
        }
        const ad: unknown = await adResponse.json();
        if (active) setPromotion(isPromotion(ad) ? ad : null);
      })
      .catch((reason: unknown) => {
        console.error("Could not load the public promotion.", reason);
      });
    return () => {
      active = false;
    };
  }, []);

  function startChat(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const message = prompt.trim();
    router.push(message ? `/public-chat?prompt=${encodeURIComponent(message)}` : "/public-chat");
  }

  return (
    <main
      className="relative min-h-screen px-5 py-12 text-[color:var(--foreground)] sm:px-8"
      style={{ backgroundColor: "var(--brand-background)" }}
    >
      <Link
        href="/login"
        aria-label="Owner access"
        title="Owner access"
        className="absolute left-2 top-2 h-2 w-2 rounded-full bg-slate-500 opacity-10 transition-opacity hover:opacity-100"
      />
      <div className="mx-auto max-w-6xl">
        <header className="flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2 text-lg font-semibold tracking-tight">
            <BrandLogo
              logoUrl={branding?.logo_url}
              name={branding?.agent_name || "Bhairav"}
              className="h-9 w-9 rounded-xl bg-primary text-[color:var(--brand-primary-foreground)]"
              iconSize={19}
            />
            {branding?.agent_name || "Bhairav"}
          </Link>
          <Link
            href="/public-login"
            className="rounded-full border border-white/20 px-4 py-2 text-sm font-medium transition hover:bg-white/10"
          >
            Sign in
          </Link>
        </header>

        <section className="mx-auto max-w-4xl pb-16 pt-24 text-center sm:pt-32">
          <p className="inline-flex items-center gap-2 rounded-full bg-white/10 px-4 py-2 text-sm font-medium text-muted-foreground">
            <Sparkles size={16} aria-hidden="true" />
            A thoughtful AI workspace for everyone
          </p>
          <h1 className="mt-7 text-4xl font-semibold tracking-tight sm:text-6xl">
            Get more done with
            <span className="block text-muted-foreground">
              a little help from {branding?.agent_name || "Bhairav"}.
            </span>
          </h1>
          <p className="mx-auto mt-6 max-w-2xl text-lg leading-8 text-muted-foreground">
            {branding?.agent_description ||
              "Ask questions, explore ideas, and create useful work in one calm, focused place."}
          </p>

          <form onSubmit={startChat} className="mx-auto mt-10 max-w-3xl">
            <label htmlFor="public-prompt" className="sr-only">
              Ask Bhairav a question
            </label>
            <div             className="flex rounded-2xl border border-white/20 bg-white/5 p-2 shadow-lg shadow-black/20 focus-within:border-primary">
              <input
                id="public-prompt"
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                placeholder="What would you like help with?"
                maxLength={4000}
                className="min-w-0 flex-1 bg-transparent px-4 py-3 text-base outline-none placeholder:text-muted-foreground"
              />
              <button
                type="submit"
                className="inline-flex shrink-0 items-center gap-2 rounded-xl bg-primary px-5 py-3 text-sm font-semibold text-[color:var(--brand-primary-foreground)] transition hover:brightness-110"
              >
                Start chat
                <ArrowRight size={16} aria-hidden="true" />
              </button>
            </div>
          </form>

          <div className="mt-5 flex flex-wrap justify-center gap-3">
            <button
              type="button"
              onClick={() => void signIn("google", { callbackUrl: "/public-chat" })}
              className="rounded-xl border border-white/20 px-5 py-3 text-sm font-medium transition hover:bg-white/10"
            >
              Continue with Google
            </button>
            <Link
              href="/public-chat"
              className="rounded-xl px-5 py-3 text-sm font-medium text-muted-foreground hover:bg-white/10"
            >
              Try without an account
            </Link>
          </div>
        </section>

        {promotion ? (
          <aside className="mx-auto mb-10 max-w-3xl rounded-xl border border-white/15 bg-white/5 px-5 py-4 text-sm">
            <span className="mr-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Sponsored
            </span>
            {promotion.target_url ? (
              <a
                href={promotion.target_url}
                target="_blank"
                rel="noreferrer"
                className="underline decoration-white/40 underline-offset-4"
              >
                {promotion.content}
              </a>
            ) : (
              promotion.content
            )}
            {promotion.video_url ? (
              <video
                className="mt-4 max-h-80 w-full rounded-xl"
                controls
                preload="metadata"
                src={promotion.video_url}
              />
            ) : null}
          </aside>
        ) : null}

      </div>
    </main>
  );
}
