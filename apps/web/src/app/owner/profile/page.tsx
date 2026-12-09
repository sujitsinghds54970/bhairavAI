"use client";

import { FormEvent, useEffect, useState } from "react";
import { startRegistration } from "@simplewebauthn/browser";
import type { PublicKeyCredentialCreationOptionsJSON } from "@simplewebauthn/browser";
import { Check, Fingerprint, LoaderCircle, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  authFetch,
  deleteOwnerPasskey,
  fetchCurrentUser,
  fetchOwnerProfile,
  listOwnerPasskeys,
  responseError,
  updateOwnerPassword,
  updateOwnerProfile,
  type OwnerPasskey,
  type OwnerProfile,
} from "@/lib/api";

interface RegistrationOptionsResponse {
  stage: "options";
  options: PublicKeyCredentialCreationOptionsJSON;
}

function isRegistrationOptions(value: unknown): value is RegistrationOptionsResponse {
  return (
    typeof value === "object" &&
    value !== null &&
    "stage" in value &&
    value.stage === "options" &&
    "options" in value &&
    typeof value.options === "object" &&
    value.options !== null
  );
}

export default function OwnerProfilePage(): React.JSX.Element {
  const router = useRouter();
  const [profile, setProfile] = useState<OwnerProfile | null>(null);
  const [passkeys, setPasskeys] = useState<OwnerPasskey[]>([]);
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchCurrentUser()
      .then(async (user) => {
        if (user.role !== "OWNER") {
          router.replace("/");
          throw new Error("Owner access is required to manage this profile.");
        }
        const [currentProfile, credentials] = await Promise.all([
          fetchOwnerProfile(),
          listOwnerPasskeys(),
        ]);
        if (!active) return;
        setProfile(currentProfile);
        setEmail(currentProfile.email ?? "");
        setUsername(currentProfile.username ?? "");
        setPasskeys(credentials);
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load owner profile.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  async function saveProfile(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const updated = await updateOwnerProfile({ email, username });
      setProfile(updated);
      setEmail(updated.email ?? "");
      setUsername(updated.username ?? "");
      setNotice("Email and username updated.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not update owner profile.");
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
      await updateOwnerPassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setNotice("Password updated.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not update password.");
    } finally {
      setBusy(false);
    }
  }

  async function removePasskey(passkey: OwnerPasskey): Promise<void> {
    if (!window.confirm(`Remove the passkey "${passkey.device_name}" from this account?`)) {
      return;
    }
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await deleteOwnerPasskey(passkey.id);
      setPasskeys(await listOwnerPasskeys());
      setNotice("Passkey removed from this account.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not remove the passkey.");
    } finally {
      setBusy(false);
    }
  }

  async function registerPasskey(): Promise<void> {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const optionsResponse = await authFetch("/passkey/register/options", {
        method: "POST",
      });
      if (!optionsResponse.ok) throw new Error(await responseError(optionsResponse));
      const responseData: unknown = await optionsResponse.json();
      if (!isRegistrationOptions(responseData)) {
        throw new Error("The server returned invalid passkey registration options.");
      }

      const credential = await startRegistration({
        optionsJSON: responseData.options,
      });
      const verificationResponse = await authFetch("/passkey/register/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ credential, device_name: "Owner passkey" }),
      });
      if (!verificationResponse.ok) {
        throw new Error(await responseError(verificationResponse));
      }
      setPasskeys(await listOwnerPasskeys());
      setNotice("Passkey registered for this device.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Passkey registration failed.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-64 items-center justify-center gap-3 text-muted-foreground">
        <LoaderCircle className="animate-spin" size={18} />
        Loading owner profile…
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <header>
        <p className="flex items-center gap-2 text-sm font-medium text-primary">
          <ShieldCheck size={16} /> OWNER ACCOUNT
        </p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">Profile settings</h1>
        <p className="mt-2 text-sm leading-6 text-muted-foreground">
          Update your sign-in details and manage this device’s passkey.
        </p>
      </header>

      {error && (
        <p role="alert" className="rounded-xl border border-red-400/30 bg-red-400/10 p-4 text-sm text-red-200">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="flex items-center gap-2 rounded-xl border border-emerald-400/30 bg-emerald-400/10 p-4 text-sm text-emerald-200">
          <Check size={16} /> {notice}
        </p>
      )}

      {profile && (
        <>
          <form onSubmit={(event) => void saveProfile(event)} className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <h2 className="text-lg font-semibold">Email and username</h2>
            <label className="block space-y-2 text-sm">
              <span>Email</span>
              <Input
                type="email"
                autoComplete="email"
                maxLength={320}
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span>Username</span>
              <Input
                autoComplete="username"
                minLength={3}
                maxLength={32}
                pattern="[A-Za-z0-9][A-Za-z0-9_.-]*"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                required
              />
              <span className="block text-xs text-muted-foreground">
                Use 3–32 letters, numbers, dots, underscores, or hyphens.
              </span>
            </label>
            <Button type="submit" disabled={busy || !email || !username}>
              {busy ? "Saving…" : "Save profile"}
            </Button>
          </form>

          <form onSubmit={(event) => void savePassword(event)} className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <h2 className="text-lg font-semibold">Change password</h2>
            <label className="block space-y-2 text-sm">
              <span>Current password</span>
              <Input
                type="password"
                autoComplete="current-password"
                maxLength={256}
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                required
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span>New password</span>
              <Input
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={256}
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                required
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span>Confirm new password</span>
              <Input
                type="password"
                autoComplete="new-password"
                minLength={12}
                maxLength={256}
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                required
              />
            </label>
            <Button type="submit" disabled={busy || !currentPassword || !newPassword || !confirmPassword}>
              {busy ? "Updating…" : "Update password"}
            </Button>
          </form>

          <section className="space-y-4 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <div>
              <h2 className="text-lg font-semibold">Passkeys</h2>
              <p className="mt-1 text-sm text-muted-foreground">
                Use Touch ID, Face ID, Windows Hello, or a security key to sign in.
              </p>
            </div>
            {passkeys.length > 0 ? (
              <ul className="space-y-2">
                {passkeys.map((passkey) => (
                  <li
                    key={passkey.id}
                    className="flex items-center gap-3 rounded-xl border border-border px-4 py-3 text-sm"
                  >
                    <Fingerprint size={17} className="text-primary" />
                    <span className="flex-1">{passkey.device_name}</span>
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => void removePasskey(passkey)}
                      disabled={busy}
                    >
                      Remove Passkey
                    </Button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">No passkeys are registered.</p>
            )}
            <Button type="button" variant="outline" onClick={() => void registerPasskey()} disabled={busy}>
              <Fingerprint size={16} />
              {busy ? "Waiting for device…" : "Register this device"}
            </Button>
          </section>
        </>
      )}
    </div>
  );
}
