"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { signIn } from "next-auth/react";
import { LockKeyhole, Mail, Phone } from "lucide-react";
import { useRouter } from "next/navigation";

import { BrandLogo } from "@/components/layout/BrandLogo";
import { useBranding } from "@/components/layout/BrandingProvider";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  authFetch,
  fetchPhoneAuthConfig,
  responseError,
} from "@/lib/api";

type PublicLoginMode = "email" | "phone-signup";
type EmailMode = "signin" | "signup";
type PhoneSignupStep = "phone" | "verify";

export default function PublicLoginPage(): React.JSX.Element {
  const router = useRouter();
  const branding = useBranding();
  const [mode, setMode] = useState<PublicLoginMode>("email");
  const [emailMode, setEmailMode] = useState<EmailMode>("signin");
  const [phoneStep, setPhoneStep] = useState<PhoneSignupStep>("phone");
  const [identifier, setIdentifier] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [signupEmail, setSignupEmail] = useState("");
  const [emailUsername, setEmailUsername] = useState("");
  const [phoneNumber, setPhoneNumber] = useState("");
  const [username, setUsername] = useState("");
  const [signupPassword, setSignupPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [requireOtp, setRequireOtp] = useState(false);
  const [debugCode, setDebugCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadingConfig, setLoadingConfig] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchPhoneAuthConfig()
      .then((config) => {
        if (active) setRequireOtp(config.require_phone_otp);
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load phone signup settings.");
        }
      })
      .finally(() => {
        if (active) setLoadingConfig(false);
      });
    return () => {
      active = false;
    };
  }, []);

  async function submitPassword(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await authFetch("/public-login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ identifier, password: loginPassword }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      router.replace("/public-chat");
      router.refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not sign in.");
    } finally {
      setBusy(false);
    }
  }

  async function submitEmailSignup(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await authFetch("/signup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          full_name: fullName,
          email: signupEmail,
          username: emailUsername,
          password: signupPassword,
        }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      router.replace("/public-chat");
      router.refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not create your account.");
    } finally {
      setBusy(false);
    }
  }

  async function submitPhoneSignup(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (requireOtp && phoneStep === "phone") {
      setBusy(true);
      setError(null);
      setDebugCode(null);
      try {
        const response = await authFetch("/phone/request-otp", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ phone_number: phoneNumber }),
        });
        if (!response.ok) throw new Error(await responseError(response));
        const result: unknown = await response.json();
        if (typeof result === "object" && result !== null && "debug_code" in result &&
          typeof result.debug_code === "string") {
          setDebugCode(result.debug_code);
        }
        setPhoneStep("verify");
      } catch (reason: unknown) {
        setError(reason instanceof Error ? reason.message : "Could not send a verification code.");
      } finally {
        setBusy(false);
      }
      return;
    }

    setBusy(true);
    setError(null);
    try {
      const endpoint = requireOtp ? "/phone/verify-otp" : "/phone/signup";
      const body = requireOtp
        ? { phone_number: phoneNumber, username, password: signupPassword, code: otp }
        : { phone_number: phoneNumber, username, password: signupPassword };
      const response = await authFetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error(await responseError(response));
      router.replace("/public-chat");
      router.refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not create your account.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-[calc(100vh-4rem)] items-center justify-center px-4 py-12">
      <Card className="w-full max-w-md border-white/10 bg-card/90 shadow-2xl shadow-black/30">
        <CardHeader className="pb-3 text-center">
          <Link href="/landing" className="mx-auto mb-2 flex items-center gap-2 font-semibold">
            <BrandLogo
              logoUrl={branding?.logo_url}
              name={branding?.agent_name || "Bhairav"}
              className="h-9 w-9 rounded-xl bg-teal-300 text-slate-950"
              iconSize={19}
            />
            {branding?.agent_name ?? "Bhairav"}
          </Link>
          <div className="mx-auto mt-3 flex h-11 w-11 items-center justify-center rounded-xl border border-teal-400/20 bg-teal-400/10 text-teal-200">
            {mode === "phone-signup" ? (
              <Phone size={19} aria-hidden="true" />
            ) : emailMode === "signin" ? (
              <LockKeyhole size={19} aria-hidden="true" />
            ) : (
              <Mail size={19} aria-hidden="true" />
            )}
          </div>
          <h1 className="mt-3 text-2xl font-semibold">
            {mode === "phone-signup"
              ? "Sign up with phone"
              : emailMode === "signin"
                ? "Sign in to your account"
                : "Create an email account"}
          </h1>
          <p className="text-sm text-muted-foreground">
            {mode === "phone-signup"
              ? requireOtp
                ? "Verify your phone number, then create your account."
                : "Create a MEMBER account with a phone number and password."
              : emailMode === "signin"
              ? "Use Google or your MEMBER account credentials."
                : "Create a MEMBER account with email, username, and password."}
          </p>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="grid grid-cols-2 rounded-xl border border-border p-1 text-sm">
            <button
              type="button"
              onClick={() => { setMode("email"); setError(null); }}
              className={`rounded-lg px-3 py-2 transition ${mode === "email" ? "bg-primary text-slate-950" : "text-muted-foreground hover:text-foreground"}`}
            >
              Email / Password
            </button>
            <button
              type="button"
              onClick={() => { setMode("phone-signup"); setError(null); }}
              className={`rounded-lg px-3 py-2 transition ${mode === "phone-signup" ? "bg-primary text-slate-950" : "text-muted-foreground hover:text-foreground"}`}
            >
              Phone signup
            </button>
          </div>

          {mode === "email" ? (
            <>
              <div className="grid grid-cols-2 rounded-lg bg-white/[0.03] p-1 text-xs">
                <button
                  type="button"
                  onClick={() => { setEmailMode("signin"); setError(null); }}
                  className={`rounded-md px-3 py-2 transition ${emailMode === "signin" ? "bg-white/10 text-foreground" : "text-muted-foreground hover:text-foreground"}`}
                >
                  Sign in
                </button>
                <button
                  type="button"
                  onClick={() => { setEmailMode("signup"); setError(null); }}
                  className={`rounded-md px-3 py-2 transition ${emailMode === "signup" ? "bg-white/10 text-foreground" : "text-muted-foreground hover:text-foreground"}`}
                >
                  Create account
                </button>
              </div>

              {emailMode === "signin" ? (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    className="w-full"
                    onClick={() => void signIn("google", { callbackUrl: "/public-chat" })}
                  >
                    Continue with Google
                  </Button>
                  <div className="flex items-center gap-3 text-xs text-muted-foreground">
                    <span className="h-px flex-1 bg-border" />
                    or continue with account
                    <span className="h-px flex-1 bg-border" />
                  </div>
                  <form onSubmit={(event) => void submitPassword(event)} className="space-y-4">
                    <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                      Email, username, or phone
                      <Input
                        autoComplete="username"
                        value={identifier}
                        onChange={(event) => setIdentifier(event.target.value)}
                        required
                      />
                    </label>
                    <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                      Password
                      <Input
                        type="password"
                        autoComplete="current-password"
                        value={loginPassword}
                        onChange={(event) => setLoginPassword(event.target.value)}
                        required
                      />
                    </label>
                    <Button className="w-full" type="submit" disabled={busy || !identifier || !loginPassword}>
                      {busy ? "Signing in…" : "Sign in"}
                    </Button>
                  </form>
                </>
              ) : (
                <form onSubmit={(event) => void submitEmailSignup(event)} className="space-y-4">
                  <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                    Full name
                    <Input
                      autoComplete="name"
                      maxLength={200}
                      value={fullName}
                      onChange={(event) => setFullName(event.target.value)}
                      required
                    />
                  </label>
                  <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                    Username
                    <Input
                      autoComplete="username"
                      minLength={3}
                      maxLength={32}
                      pattern="[A-Za-z0-9][A-Za-z0-9_.-]*"
                      value={emailUsername}
                      onChange={(event) => setEmailUsername(event.target.value)}
                      required
                    />
                  </label>
                  <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                    Email
                    <Input
                      type="email"
                      autoComplete="email"
                      value={signupEmail}
                      onChange={(event) => setSignupEmail(event.target.value)}
                      required
                    />
                  </label>
                  <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                    Password (at least 12 characters)
                    <Input
                      type="password"
                      autoComplete="new-password"
                      minLength={12}
                      maxLength={256}
                      value={signupPassword}
                      onChange={(event) => setSignupPassword(event.target.value)}
                      required
                    />
                  </label>
                  <Button
                    className="w-full"
                    type="submit"
                    disabled={busy || !fullName || !signupEmail || !emailUsername || signupPassword.length < 12}
                  >
                    {busy ? "Creating account…" : "Create account"}
                  </Button>
                </form>
              )}
            </>
          ) : (
            <form onSubmit={(event) => void submitPhoneSignup(event)} className="space-y-4">
              <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                Phone number (international format)
                <Input
                  type="tel"
                  autoComplete="tel"
                  placeholder="+14155552671"
                  value={phoneNumber}
                  onChange={(event) => setPhoneNumber(event.target.value)}
                  required
                  readOnly={requireOtp && phoneStep === "verify"}
                />
              </label>
              {(!requireOtp || phoneStep === "verify") && (
                <>
                  {requireOtp && (
                    <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                      Verification code
                      <Input
                        inputMode="numeric"
                        autoComplete="one-time-code"
                        pattern="[0-9]{6}"
                        maxLength={6}
                        value={otp}
                        onChange={(event) => setOtp(event.target.value)}
                        required
                      />
                    </label>
                  )}
                  <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                    Username
                    <Input
                      autoComplete="username"
                      minLength={3}
                      maxLength={32}
                      value={username}
                      onChange={(event) => setUsername(event.target.value)}
                      required
                    />
                  </label>
                  <label className="block space-y-2 text-xs font-medium text-muted-foreground">
                    Password (at least 12 characters)
                    <Input
                      type="password"
                      autoComplete="new-password"
                      minLength={12}
                      maxLength={256}
                      value={signupPassword}
                      onChange={(event) => setSignupPassword(event.target.value)}
                      required
                    />
                  </label>
                </>
              )}
              {debugCode && (
                <p role="status" className="rounded-lg border border-amber-400/30 bg-amber-400/10 p-3 text-sm text-amber-100">
                  Local mock SMS code: <strong className="font-mono">{debugCode}</strong>
                </p>
              )}
              <Button
                className="w-full"
                type="submit"
                disabled={
                  busy ||
                  loadingConfig ||
                  !phoneNumber ||
                  (requireOtp && phoneStep === "verify" && (!otp || !username || !signupPassword)) ||
                  (!requireOtp && (!username || !signupPassword))
                }
              >
                {busy
                  ? requireOtp && phoneStep === "phone" ? "Sending code…" : "Creating account…"
                  : requireOtp && phoneStep === "phone"
                    ? "Send verification code"
                    : requireOtp
                      ? "Verify and create account"
                      : "Create account"}
              </Button>
              {requireOtp && phoneStep === "verify" && (
                <button
                  type="button"
                  onClick={() => { setPhoneStep("phone"); setOtp(""); setDebugCode(null); }}
                  className="w-full text-center text-xs text-muted-foreground hover:text-foreground"
                >
                  Use a different phone number
                </button>
              )}
            </form>
          )}

          {error && (
            <p role="alert" className="rounded-lg border border-red-500/20 bg-red-500/[0.06] p-3 text-sm text-red-300">
              {error}
            </p>
          )}
          <p className="text-center text-xs text-muted-foreground">
            <Link href="/landing" className="text-teal-200 hover:underline">
              Back to Bhairav
            </Link>
          </p>
        </CardContent>
      </Card>
    </main>
  );
}
