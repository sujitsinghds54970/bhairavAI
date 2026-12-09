"use client";

import { startAuthentication } from "@simplewebauthn/browser";
import type { PublicKeyCredentialRequestOptionsJSON } from "@simplewebauthn/browser";
import { useEffect, useState } from "react";

import {
  authFetch,
  enrollOwnerVoiceAccess,
  fetchOwnerVoiceAccessStatus,
  revokeOwnerVoiceAccess,
  verifyOwnerVoiceAccess,
  type OwnerVoiceAccessPermit,
  type OwnerVoiceAccessStatus,
} from "@/lib/api";
import { useSpeechRecognition } from "@/hooks/useSpeechRecognition";

function isOptions(value: unknown): value is { options: PublicKeyCredentialRequestOptionsJSON } {
  return (
    typeof value === "object" &&
    value !== null &&
    "options" in value &&
    typeof value.options === "object"
  );
}

export function SecureVoiceAccessPanel(): React.JSX.Element {
  const [status, setStatus] = useState<OwnerVoiceAccessStatus | null>(null);
  const [sentence, setSentence] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [testSentence, setTestSentence] = useState("");
  const [permit, setPermit] = useState<OwnerVoiceAccessPermit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const speechRecognition = useSpeechRecognition();

  async function refreshStatus(): Promise<void> {
    try {
      setStatus(await fetchOwnerVoiceAccessStatus());
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not load voice-access status.");
    }
  }

  useEffect(() => {
    void refreshStatus();
  }, []);

  async function verifyPasskey(): Promise<void> {
    const optionsResponse = await authFetch("/passkey/login/options", { method: "POST" });
    if (!optionsResponse.ok) throw new Error(await authFetchError(optionsResponse));
    const optionsValue: unknown = await optionsResponse.json();
    if (!isOptions(optionsValue)) throw new Error("The passkey challenge was invalid.");
    const credential = await startAuthentication({ optionsJSON: optionsValue.options });
    const verifyResponse = await authFetch("/passkey/login/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ credential }),
    });
    if (!verifyResponse.ok) throw new Error(await authFetchError(verifyResponse));
  }

  async function enroll(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await verifyPasskey();
      const nextStatus = await enrollOwnerVoiceAccess(sentence, confirmation);
      setStatus(nextStatus);
      setSentence("");
      setConfirmation("");
      setPermit(null);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Voice-access enrollment failed.");
    } finally {
      setBusy(false);
    }
  }

  async function verifySentence(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      const nextPermit = await verifyOwnerVoiceAccess(testSentence);
      setPermit(nextPermit);
      setTestSentence("");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Verification was unsuccessful.");
    } finally {
      setBusy(false);
    }
  }

  async function revoke(): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await verifyPasskey();
      await revokeOwnerVoiceAccess();
      setPermit(null);
      await refreshStatus();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not revoke voice access.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mt-4 rounded-xl border border-amber-500/20 p-4">
      <h3 className="font-semibold">Secure Voice Access</h3>
      <p className="mt-1 text-sm text-muted-foreground">
        Wake detection and the private sentence do not replace your Owner session or passkey.
      </p>
      <div className="mt-3 text-sm">
        Registered: <strong>{status?.registered ? "Yes" : "No"}</strong>
        {" · "}Enabled: <strong>{status?.enabled ? "Yes" : "No"}</strong>
      </div>

      <label className="mt-4 block text-sm">
        Private sentence
        <input
          type="password"
          value={sentence}
          onChange={(event) => setSentence(event.target.value)}
          minLength={15}
          maxLength={64}
          className="mt-1 w-full rounded border px-3 py-2"
          autoComplete="new-password"
        />
      </label>
      <label className="mt-3 block text-sm">
        Confirm private sentence
        <input
          type="password"
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
          minLength={15}
          maxLength={64}
          className="mt-1 w-full rounded border px-3 py-2"
          autoComplete="new-password"
        />
      </label>
      <button
        type="button"
        disabled={busy}
        onClick={() => void enroll()}
        className="mt-3 rounded border px-3 py-2 text-sm"
      >
        Verify passkey and register sentence
      </button>

      {status?.enabled && (
        <>
          <label className="mt-5 block text-sm">
            Test private sentence
            <input
              type="password"
              value={testSentence}
              onChange={(event) => setTestSentence(event.target.value)}
              className="mt-1 w-full rounded border px-3 py-2"
              autoComplete="off"
            />
          </label>
          <button
            type="button"
            disabled={busy || speechRecognition.listening}
            onClick={() => void speechRecognition.startCapture(setTestSentence)}
            className="mt-2 rounded border px-3 py-2 text-sm"
          >
            {speechRecognition.listening ? "Listening locally…" : "Speak sentence locally"}
          </button>
          {speechRecognition.error && (
            <p role="status" className="mt-2 text-sm text-amber-200">
              {speechRecognition.error}
            </p>
          )}
          <div className="mt-3 flex gap-2">
            <button type="button" disabled={busy} onClick={() => void verifySentence()} className="rounded border px-3 py-2 text-sm">
              Test verification
            </button>
            <button type="button" disabled={busy} onClick={() => void revoke()} className="rounded border px-3 py-2 text-sm">
              Revoke voice access
            </button>
          </div>
        </>
      )}

      {permit && (
        <p role="status" className="mt-3 rounded border border-emerald-500/20 p-3 text-sm text-emerald-200">
          Verification complete. Voice permit is valid for {permit.expires_in} seconds.
        </p>
      )}
      {error && <p role="alert" className="mt-3 rounded border border-red-500/20 p-3 text-sm text-red-200">{error}</p>}
    </section>
  );
}

async function authFetchError(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => null);
  if (
    typeof body === "object" &&
    body !== null &&
    "detail" in body &&
    typeof body.detail === "string"
  ) {
    return body.detail;
  }
  return `Request failed (${response.status})`;
}
