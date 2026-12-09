"use client";

import { FormEvent, useEffect, useState } from "react";
import { startAuthentication } from "@simplewebauthn/browser";
import type { PublicKeyCredentialRequestOptionsJSON } from "@simplewebauthn/browser";
import { Fingerprint, LockKeyhole } from "lucide-react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { authFetch, responseError } from "@/lib/api";

type LoginTab = "password" | "passkey";

interface ChallengeResponse {
  stage: "options";
  options: PublicKeyCredentialRequestOptionsJSON;
}

function isChallengeResponse(value: unknown): value is ChallengeResponse {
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

function isAdminResponse(value: unknown): boolean {
  return (
    typeof value === "object" &&
    value !== null &&
    "is_saas_admin" in value &&
    value.is_saas_admin === true
  );
}

export default function LoginPage(): React.JSX.Element {
  const router = useRouter();
  const [tab, setTab] = useState<LoginTab>("password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deploymentMode, setDeploymentMode] = useState<"personal" | "saas" | null>(null);

  useEffect(() => {
    let active = true;
    void authFetch("/status")
      .then(async (response) => {
        if (!response.ok) throw new Error(await responseError(response));
        const status: unknown = await response.json();
        if (typeof status === "object" && status !== null) {
          if (
            "deployment_mode" in status &&
            (status.deployment_mode === "personal" || status.deployment_mode === "saas")
          ) {
            if (active) setDeploymentMode(status.deployment_mode);
            if (status.deployment_mode === "saas" && active) setTab("password");
          }
          if (
            active &&
            "deployment_mode" in status &&
            status.deployment_mode === "personal" &&
            "setup_required" in status &&
            status.setup_required === true
          ) {
            router.replace("/setup");
          }
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not check owner setup status.");
        }
      });
    return () => {
      active = false;
    };
  }, [router]);

  function authenticated(isSaasAdmin = false): void {
    router.replace(isSaasAdmin ? "/saas-admin" : "/");
    router.refresh();
  }

  async function submitPassword(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await authFetch("/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, master_password: password }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      authenticated(isAdminResponse(await response.json()));
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Password authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  async function submitPasskey(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const optionsResponse = await authFetch("/passkey/login/options", {
        method: "POST",
      });
      if (!optionsResponse.ok) throw new Error(await responseError(optionsResponse));
      const responseData: unknown = await optionsResponse.json();
      if (!isChallengeResponse(responseData)) {
        throw new Error("The server returned invalid passkey options.");
      }

      const credential = await startAuthentication({
        optionsJSON: responseData.options,
      });
      const verificationResponse = await authFetch("/passkey/login/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ credential }),
      });
      if (!verificationResponse.ok) {
        throw new Error(await responseError(verificationResponse));
      }
      authenticated(isAdminResponse(await verificationResponse.json()));
    } catch (reason: unknown) {
      const details = reason instanceof Error ? `: ${reason.message}` : ".";
      setError(
        `Passkey login failed${details} Please ensure the site is not flagged as 'Dangerous' by Chrome. Use password login as a fallback.`,
      );
    } finally {
      setBusy(false);
    }
  }

  const allTabs: { id: LoginTab; label: string; icon: typeof LockKeyhole }[] = [
    { id: "password", label: "Password", icon: LockKeyhole },
    { id: "passkey", label: "Passkey", icon: Fingerprint },
  ];
  const tabs = deploymentMode === "saas" ? allTabs.slice(0, 1) : allTabs;

  return (
    <div className="mx-auto flex min-h-[calc(100vh-160px)] max-w-md items-center justify-center">
      <Card className="w-full border-white/10 bg-card/90 shadow-2xl shadow-black/30">
        <CardHeader className="pb-2 text-center">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl border border-teal-400/20 bg-teal-400/10 text-teal-300">
            <LockKeyhole size={21} />
          </div>
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-teal-300">Sovereign Access</p>
          <h1 className="mt-2 text-2xl font-semibold">Welcome back</h1>
          <p className="mt-2 text-sm text-muted-foreground">Authenticate to access your private command center.</p>
        </CardHeader>
        <CardContent className="pt-4">
          <div role="tablist" aria-label="Authentication method" className="mb-5 grid grid-cols-3 rounded-lg border border-border bg-black/20 p-1">
            {tabs.map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                id={`${id}-tab`}
                type="button"
                role="tab"
                aria-selected={tab === id}
                onClick={() => {
                  setTab(id);
                  setError(null);
                }}
                className={`flex items-center justify-center gap-1.5 rounded-md px-2 py-2 text-xs transition ${
                  tab === id ? "bg-white/10 text-foreground" : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <Icon size={14} /> {label}
              </button>
            ))}
          </div>

          {tab === "password" && (
            <form onSubmit={(event) => void submitPassword(event)} className="space-y-4">
              <div>
                <label htmlFor="login-email" className="mb-2 block text-xs font-medium text-muted-foreground">
                  Email
                </label>
                <Input
                  id="login-email"
                  type="email"
                  autoComplete="username"
                  placeholder="owner@bhairav.local"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  required
                />
              </div>
              <div>
                <label htmlFor="master-password" className="mb-2 block text-xs font-medium text-muted-foreground">
                  Password
                </label>
                <Input
                  id="master-password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
              </div>
              <Button className="w-full" type="submit" disabled={busy || !email || !password}>
                {busy ? "Signing in…" : "Sign in"}
              </Button>
            </form>
          )}

          {tab === "passkey" && (
            <div className="space-y-4 text-center">
              <p className="text-sm leading-relaxed text-muted-foreground">
                Use Face ID, Touch ID, Windows Hello, or your security key.
              </p>
              <Button className="w-full" onClick={() => void submitPasskey()} disabled={busy}>
                <Fingerprint size={16} /> {busy ? "Waiting for passkey…" : "Continue with passkey"}
              </Button>
            </div>
          )}

          {error && <p role="alert" className="mt-4 rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300">{error}</p>}
          <p className="mt-5 text-center text-[11px] text-muted-foreground">
            Private Super CEO access · Protected by Bhairav Core
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
