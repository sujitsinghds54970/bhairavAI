"use client";

import { FormEvent, useEffect, useState } from "react";
import { startRegistration } from "@simplewebauthn/browser";
import type { PublicKeyCredentialCreationOptionsJSON } from "@simplewebauthn/browser";
import { Fingerprint, KeyRound } from "lucide-react";
import { useRouter } from "next/navigation";

import { VoiceRecorder } from "@/components/auth/VoiceRecorder";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { authFetch, initializeOwner, responseError } from "@/lib/api";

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

export default function SetupPage(): React.JSX.Element {
  const router = useRouter();
  const [setupAllowed, setSetupAllowed] = useState<boolean | "unavailable" | null>(null);
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [audio, setAudio] = useState<Blob | null>(null);
  const [complete, setComplete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void authFetch("/status")
      .then(async (response) => {
        if (!response.ok) throw new Error(await responseError(response));
        const status: unknown = await response.json();
        if (
          typeof status !== "object" ||
          status === null ||
          !("setup_required" in status) ||
          typeof status.setup_required !== "boolean"
        ) {
          throw new Error("The server returned an invalid setup status.");
        }
        if (!active) return;
        setSetupAllowed(status.setup_required);
        if (!status.setup_required) router.replace("/login");
      })
      .catch((reason: unknown) => {
        if (active) {
          setSetupAllowed("unavailable");
          setError(reason instanceof Error ? reason.message : "Could not check setup status.");
        }
      });
    return () => {
      active = false;
    };
  }, [router]);

  async function submitSetup(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setError(null);
    setNotice(null);
    if (password.length < 12) {
      setError("Choose a master password with at least 12 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("The password confirmation does not match.");
      return;
    }
    if (!audio) {
      setError("Record a voice sample before completing setup.");
      return;
    }
    setBusy(true);
    const progressTimer = setTimeout(() => {
      setNotice("Voice models are initializing for first use. This can take several minutes; keep this page open.");
    }, 2500);
    try {
      await initializeOwner(password, passphrase, audio);
      setComplete(true);
      setPassword("");
      setConfirmPassword("");
      setPassphrase("");
      setAudio(null);
      setNotice("Owner account and encrypted voice profile created.");
      router.replace("/login");
      router.refresh();
    } catch (reason: unknown) {
      setNotice(null);
      setError(reason instanceof Error ? reason.message : "Owner setup failed.");
    } finally {
      clearTimeout(progressTimer);
      setBusy(false);
    }
  }

  async function addPasskey(): Promise<void> {
    setBusy(true);
    setError(null);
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
      const verifyResponse = await authFetch("/passkey/register/verify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          credential,
          device_name: "Owner passkey",
        }),
      });
      if (!verifyResponse.ok) throw new Error(await responseError(verifyResponse));
      setNotice("Passkey registered. This device can now use Face ID or its platform authenticator.");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Passkey registration failed.");
    } finally {
      setBusy(false);
    }
  }

  if (setupAllowed === null) {
    return <p className="py-16 text-center text-sm text-muted-foreground">Checking owner setup…</p>;
  }

  if (setupAllowed === "unavailable") {
    return (
      <p role="alert" className="mx-auto max-w-lg py-16 text-center text-sm text-red-300">
        {error ?? "Could not check setup status."} Restart the API and refresh this page.
      </p>
    );
  }

  return (
    <div className="mx-auto flex min-h-[calc(100vh-160px)] max-w-lg items-center justify-center">
      <Card className="w-full border-white/10 bg-card/90 shadow-2xl shadow-black/30">
        <CardHeader className="pb-2 text-center">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl border border-teal-400/20 bg-teal-400/10 text-teal-300">
            <KeyRound size={21} />
          </div>
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-teal-300">One-time initialization</p>
          <h1 className="mt-2 text-2xl font-semibold">Create your owner account</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Registration closes after setup. Credentials and voice profile are bound to this owner.
          </p>
        </CardHeader>
        <CardContent className="pt-4">
          {!setupAllowed && !complete && (
            <div role="alert" className="rounded-lg border border-red-500/20 bg-red-500/[0.06] p-4 text-sm text-red-300">
              Owner setup is already complete. Sign in instead.
              <Button className="mt-3 w-full" variant="outline" onClick={() => router.replace("/login")}>
                Go to login
              </Button>
            </div>
          )}

          {setupAllowed && !complete && (
            <form onSubmit={(event) => void submitSetup(event)} className="space-y-4">
              <div>
                <label htmlFor="new-password" className="mb-2 block text-xs font-medium text-muted-foreground">
                  Master password (12+ characters)
                </label>
                <Input
                  id="new-password"
                  type="password"
                  autoComplete="new-password"
                  minLength={12}
                  maxLength={256}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
              </div>
              <div>
                <label htmlFor="confirm-password" className="mb-2 block text-xs font-medium text-muted-foreground">
                  Confirm master password
                </label>
                <Input
                  id="confirm-password"
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  required
                />
              </div>
              <div>
                <label htmlFor="voice-passphrase" className="mb-2 block text-xs font-medium text-muted-foreground">
                  Voice passphrase (at least four words)
                </label>
                <Input
                  id="voice-passphrase"
                  value={passphrase}
                  onChange={(event) => setPassphrase(event.target.value)}
                  autoComplete="off"
                  placeholder="Use a phrase you can repeat exactly"
                  required
                />
              </div>
              <VoiceRecorder audio={audio} onAudioReady={setAudio} />
              <p className="text-xs leading-relaxed text-amber-200/80">
                Voice matching is not liveness detection. A recording may be replayed; register a passkey for stronger protection.
              </p>
              <Button className="w-full" type="submit" disabled={busy || !audio}>
                {busy ? "Creating owner profile…" : "Initialize Bhairav"}
              </Button>
            </form>
          )}

          {complete && (
            <div className="space-y-4">
              <p className="text-sm leading-relaxed text-muted-foreground">
                Your master password is protected with Argon2id. Your voice embedding is encrypted at rest.
              </p>
              <Button className="w-full" variant="outline" onClick={() => void addPasskey()} disabled={busy}>
                <Fingerprint size={16} /> {busy ? "Registering passkey…" : "Add a passkey (recommended)"}
              </Button>
              <Button className="w-full" onClick={() => router.replace("/")}>
                Continue to command center
              </Button>
            </div>
          )}
          {notice && <p role="status" className="mt-4 text-sm text-emerald-300">{notice}</p>}
          {error && <p role="alert" className="mt-4 rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300">{error}</p>}
        </CardContent>
      </Card>
    </div>
  );
}
