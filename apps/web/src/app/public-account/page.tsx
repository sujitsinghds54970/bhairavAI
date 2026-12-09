"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Check, LoaderCircle, LockKeyhole, Settings2, UserRound } from "lucide-react";

import { BrandLogo } from "@/components/layout/BrandLogo";
import { useBranding } from "@/components/layout/BrandingProvider";
import { PublicAccountMenu } from "@/components/public/PublicAccountMenu";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  fetchPublicAccountProfile,
  updatePublicAccountPassword,
  updatePublicAccountProfile,
  type PublicAccountProfile,
} from "@/lib/api";
import {
  DEFAULT_PUBLIC_CHAT_PREFERENCES,
  PUBLIC_CHAT_PREFERENCES_KEY,
  parsePublicChatPreferences,
  type PublicChatPreferences,
} from "@/lib/public-chat-preferences";

type SettingsTab = "profile" | "security" | "settings";

export default function PublicAccountPage(): React.JSX.Element {
  const router = useRouter();
  const branding = useBranding();
  const [tab, setTab] = useState<SettingsTab>("profile");
  const [profile, setProfile] = useState<PublicAccountProfile | null>(null);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [preferences, setPreferences] = useState(DEFAULT_PUBLIC_CHAT_PREFERENCES);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (window.location.hash === "#settings") setTab("settings");
    const handleHashChange = (): void => {
      if (window.location.hash === "#settings") setTab("settings");
    };
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);

  useEffect(() => {
    let active = true;
    void fetchPublicAccountProfile()
      .then((current) => {
        if (!active) return;
        setProfile(current);
        setFullName(current.full_name);
        setEmail(current.email ?? "");
        setUsername(current.username ?? "");
      })
      .catch((reason: unknown) => {
        if (!active) return;
        if (reason instanceof Error && reason.message.includes("Authentication required")) {
          router.replace("/public-login");
          return;
        }
        setError(reason instanceof Error ? reason.message : "Could not load your profile.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    try {
      const stored = window.localStorage.getItem(PUBLIC_CHAT_PREFERENCES_KEY);
      setPreferences(parsePublicChatPreferences(stored));
    } catch (reason: unknown) {
      console.error("Could not load public chat preferences.", reason);
    }
    return () => {
      active = false;
    };
  }, [router]);

  async function saveProfile(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await updatePublicAccountProfile({
        full_name: fullName,
        email: email.trim() || null,
        username: username.trim() || null,
      });
      setProfile(updated);
      setFullName(updated.full_name);
      setEmail(updated.email ?? "");
      setUsername(updated.username ?? "");
      setNotice("Your profile has been updated.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not update your profile.");
    } finally {
      setBusy(false);
    }
  }

  async function savePassword(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setError(null);
    setNotice(null);
    if (newPassword !== confirmPassword) {
      setError("The new password confirmation does not match.");
      return;
    }
    setBusy(true);
    try {
      await updatePublicAccountPassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setNotice("Your password has been updated.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not update your password.");
    } finally {
      setBusy(false);
    }
  }

  function updatePreferences(next: PublicChatPreferences): void {
    setPreferences(next);
    try {
      window.localStorage.setItem(PUBLIC_CHAT_PREFERENCES_KEY, JSON.stringify(next));
      window.dispatchEvent(new Event("public-chat-preferences-updated"));
      setNotice("Chat preferences saved on this device.");
      setError(null);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not save chat preferences.");
    }
  }

  const account = profile
    ? { name: profile.full_name, email: profile.email }
    : null;
  const tabs: { id: SettingsTab; label: string; icon: typeof UserRound }[] = [
    { id: "profile", label: "Profile", icon: UserRound },
    { id: "security", label: "Security", icon: LockKeyhole },
    { id: "settings", label: "Chat preferences", icon: Settings2 },
  ];

  return (
    <div className="min-h-screen bg-slate-950 text-foreground">
      <header className="flex h-16 items-center justify-between border-b border-white/[0.08] px-4 sm:px-8">
        <div className="flex items-center gap-3">
          <Link
            href="/public-chat"
            className="grid h-9 w-9 place-items-center rounded-lg border border-white/10 transition hover:bg-white/[0.06]"
            aria-label="Back to chat"
          >
            <ArrowLeft size={17} />
          </Link>
          <BrandLogo
            logoUrl={branding?.logo_url}
            name={branding?.agent_name || "Bhairav"}
            className="h-9 w-9 rounded-xl bg-primary/15 text-primary"
          />
          <span className="font-semibold">{branding?.agent_name || "Bhairav"}</span>
        </div>
        <PublicAccountMenu account={account} placement="down" />
      </header>

      <main className="mx-auto grid max-w-5xl gap-8 px-4 py-8 sm:px-8 md:grid-cols-[220px_minmax(0,1fr)]">
        <aside>
          <p className="mb-4 text-xs font-semibold uppercase tracking-[0.16em] text-muted-foreground">
            Account
          </p>
          <nav aria-label="Account settings" className="flex gap-2 overflow-x-auto md:flex-col">
            {tabs.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                type="button"
                aria-current={tab === id ? "page" : undefined}
                onClick={() => setTab(id)}
                className={`flex shrink-0 items-center gap-2 rounded-xl px-3 py-2.5 text-left text-sm transition ${
                  tab === id
                    ? "bg-primary/15 text-primary"
                    : "text-muted-foreground hover:bg-white/[0.06] hover:text-foreground"
                }`}
              >
                <Icon size={16} />
                {label}
              </button>
            ))}
          </nav>
          <Link
            href="/public-chat"
            className="mt-6 hidden items-center gap-2 px-3 text-sm text-muted-foreground hover:text-foreground md:flex"
          >
            <ArrowLeft size={15} />
            Return to chat
          </Link>
        </aside>

        <section className="min-w-0">
          <p className="text-sm font-medium text-primary">PUBLIC ACCOUNT</p>
          <h1 className="mt-1 text-3xl font-semibold tracking-tight">
            {tab === "profile" ? "Profile" : tab === "security" ? "Security" : "Chat preferences"}
          </h1>
          <p className="mt-2 text-sm leading-6 text-muted-foreground">
            Manage the information and chat experience for your Bhairav account.
          </p>

          {error ? (
            <p role="alert" className="mt-5 rounded-xl border border-red-400/30 bg-red-400/10 p-3 text-sm text-red-200">
              {error}
            </p>
          ) : null}
          {notice ? (
            <p role="status" className="mt-5 flex items-center gap-2 rounded-xl border border-emerald-400/20 bg-emerald-400/[0.07] p-3 text-sm text-emerald-200">
              <Check size={16} />
              {notice}
            </p>
          ) : null}

          {loading ? (
            <div className="flex min-h-56 items-center justify-center gap-2 text-sm text-muted-foreground">
              <LoaderCircle className="animate-spin" size={17} />
              Loading account…
            </div>
          ) : tab === "profile" ? (
            <form onSubmit={(event) => void saveProfile(event)} className="mt-6 space-y-5 rounded-2xl border border-white/10 bg-white/[0.025] p-5 sm:p-7">
              <label className="block space-y-2 text-sm">
                <span>Full name</span>
                <Input required maxLength={200} value={fullName} onChange={(event) => setFullName(event.target.value)} />
              </label>
              <label className="block space-y-2 text-sm">
                <span>Email address <span className="text-muted-foreground">(optional)</span></span>
                <Input type="email" maxLength={320} value={email} onChange={(event) => setEmail(event.target.value)} />
              </label>
              <label className="block space-y-2 text-sm">
                <span>Username <span className="text-muted-foreground">(optional)</span></span>
                <Input minLength={3} maxLength={32} pattern="[A-Za-z0-9][A-Za-z0-9_.-]*" value={username} onChange={(event) => setUsername(event.target.value)} />
                <span className="block text-xs text-muted-foreground">Use 3–32 letters, numbers, dots, underscores, or hyphens.</span>
              </label>
              <label className="block space-y-2 text-sm">
                <span>Phone number</span>
                <Input disabled value={profile?.phone_number ?? "Not linked"} />
              </label>
              <Button type="submit" disabled={busy}>
                {busy ? "Saving…" : "Save profile"}
              </Button>
            </form>
          ) : tab === "security" ? (
            <form onSubmit={(event) => void savePassword(event)} className="mt-6 space-y-5 rounded-2xl border border-white/10 bg-white/[0.025] p-5 sm:p-7">
              <p className="text-sm leading-6 text-muted-foreground">
                Confirm your current password before choosing a new one. Use at least 12 characters.
              </p>
              <label className="block space-y-2 text-sm">
                <span>Current password</span>
                <Input required type="password" autoComplete="current-password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} />
              </label>
              <label className="block space-y-2 text-sm">
                <span>New password</span>
                <Input required minLength={12} maxLength={256} type="password" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} />
              </label>
              <label className="block space-y-2 text-sm">
                <span>Confirm new password</span>
                <Input required minLength={12} maxLength={256} type="password" autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} />
              </label>
              <Button type="submit" disabled={busy}>
                {busy ? "Updating…" : "Update password"}
              </Button>
            </form>
          ) : (
            <div className="mt-6 divide-y divide-white/10 rounded-2xl border border-white/10 bg-white/[0.025] px-5 sm:px-7">
              {([
                ["enterToSend", "Enter sends message", "Press Enter to send, or Shift+Enter to add a new line."],
                ["compactSpacing", "Compact chat spacing", "Reduce vertical space between messages."],
                ["reduceMotion", "Reduce animations", "Use fewer movement and transition effects in chat."],
              ] as const).map(([key, title, description]) => (
                <label key={key} className="flex cursor-pointer items-center justify-between gap-5 py-5">
                  <span>
                    <span className="block text-sm font-medium">{title}</span>
                    <span className="mt-1 block text-xs leading-5 text-muted-foreground">{description}</span>
                  </span>
                  <input
                    type="checkbox"
                    checked={preferences[key]}
                    onChange={(event) => updatePreferences({ ...preferences, [key]: event.target.checked })}
                    className="h-4 w-4 accent-teal-400"
                  />
                </label>
              ))}
              <p className="py-4 text-xs text-muted-foreground">Preferences are saved in this browser.</p>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
