"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, ImageUp, LoaderCircle, Palette, Settings2, ShieldCheck } from "lucide-react";
import { OwnerWakeTestUtility } from "@/components/voice/OwnerWakeTestUtility";
import { SecureVoiceAccessPanel } from "@/components/voice/SecureVoiceAccessPanel";

import {
  fetchCurrentUser,
  fetchOwnerBranding,
  fetchOwnerModelConfig,
  uploadBrandAsset,
  updateOwnerBranding,
  updateOwnerModelConfig,
  type OwnerModelConfig,
  type BrandingSettings,
} from "@/lib/api";

export default function OwnerSettingsPage(): React.JSX.Element {
  const router = useRouter();
  const [settings, setSettings] = useState<BrandingSettings | null>(null);
  const [modelConfig, setModelConfig] = useState<OwnerModelConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingModels, setSavingModels] = useState(false);
  const [uploadingAsset, setUploadingAsset] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [modelsSaved, setModelsSaved] = useState(false);

  useEffect(() => {
    let active = true;
    void fetchCurrentUser()
      .then(async (user) => {
        if (user.role !== "OWNER") {
          router.replace("/");
          throw new Error("Owner access is required to manage brand settings.");
        }
        const [current, models] = await Promise.all([
          fetchOwnerBranding(),
          fetchOwnerModelConfig(),
        ]);
        if (active) {
          setSettings(current);
          setModelConfig(models);
        }
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "Could not load owner settings.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [router]);

  function update<K extends keyof BrandingSettings>(
    key: K,
    value: BrandingSettings[K],
  ): void {
    setSettings((current) => (current ? { ...current, [key]: value } : current));
    setSaved(false);
  }

  function updateModelConfig<K extends keyof OwnerModelConfig>(
    key: K,
    value: OwnerModelConfig[K],
  ): void {
    setModelConfig((current) => (current ? { ...current, [key]: value } : current));
    setModelsSaved(false);
  }

  async function saveModels(): Promise<void> {
    if (!modelConfig || savingModels) return;
    setError(null);
    setModelsSaved(false);
    setSavingModels(true);
    try {
      setModelConfig(await updateOwnerModelConfig(modelConfig));
      setModelsSaved(true);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not save model configuration.");
    } finally {
      setSavingModels(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!settings || saving) return;
    setError(null);
    setSaved(false);
    setSaving(true);
    try {
      const values: Omit<BrandingSettings, "updated_at"> = settings;
      const updated = await updateOwnerBranding({
        ...values,
        promo_content: values.promo_content?.trim() || null,
        promo_target_url: values.promo_target_url?.trim() || null,
        promo_video_url: values.promo_video_url?.trim() || null,
      });
      setSettings(updated);
      setSaved(true);
      window.dispatchEvent(new Event("brand-settings-updated"));
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not save brand settings.");
    } finally {
      setSaving(false);
    }
  }

  async function uploadAsset(kind: "logo" | "favicon", file: File): Promise<void> {
    setError(null);
    setSaved(false);
    setUploadingAsset(true);
    try {
      const url = await uploadBrandAsset(kind, file);
      update(kind === "logo" ? "logo_url" : "favicon_url", url);
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : `Could not upload ${kind}.`);
    } finally {
      setUploadingAsset(false);
    }
  }

  if (loading) {
    return (
      <div className="flex min-h-64 items-center justify-center gap-3 text-muted-foreground">
        <LoaderCircle className="animate-spin" size={18} />
        Loading owner settings…
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <header>
        <p className="flex items-center gap-2 text-sm font-medium text-primary">
          <ShieldCheck size={16} /> OWNER CONTROL PANEL
        </p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">Brand and agent identity</h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-muted-foreground">
          These saved settings are the source for the public landing page and the assistant’s
          identity. Changes are shared across the workspace.
        </p>
      </header>

      {error && (
        <p role="alert" className="rounded-xl border border-red-400/30 bg-red-400/10 p-4 text-sm text-red-200">
          {error}
        </p>
      )}
      {saved && (
        <p role="status" className="flex items-center gap-2 rounded-xl border border-emerald-400/30 bg-emerald-400/10 p-4 text-sm text-emerald-200">
          <Check size={16} /> Settings saved and branding refreshed.
        </p>
      )}
      {modelsSaved && (
        <p role="status" className="flex items-center gap-2 rounded-xl border border-emerald-400/30 bg-emerald-400/10 p-4 text-sm text-emerald-200">
          <Check size={16} /> Model configuration saved for new chat requests.
        </p>
      )}

      {settings && modelConfig && (
        <form onSubmit={(event) => void save(event)} className="space-y-6">
          <section className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <div className="flex items-center gap-2 font-semibold">
              <Settings2 className="text-primary" size={18} />
              Agent identity
            </div>
            <label className="block space-y-2 text-sm">
              <span>Agent name</span>
              <input
                required
                maxLength={100}
                value={settings.agent_name}
                onChange={(event) => update("agent_name", event.target.value)}
                className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5 outline-none focus:border-primary"
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span>Creator name</span>
              <input
                required
                maxLength={200}
                value={settings.creator_name}
                onChange={(event) => update("creator_name", event.target.value)}
                className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5 outline-none focus:border-primary"
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span>Agent description and purpose</span>
              <textarea
                required
                maxLength={1000}
                rows={3}
                value={settings.agent_description}
                onChange={(event) => update("agent_description", event.target.value)}
                className="w-full resize-y rounded-xl border border-border bg-black/20 px-3 py-2.5 outline-none focus:border-primary"
              />
            </label>
          </section>

          <section className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <div className="flex items-center gap-2 font-semibold">
              <Palette className="text-primary" size={18} />
              Workspace and landing-page colors
            </div>
            <div className="grid gap-4 sm:grid-cols-3">
              {([
                ["primary_color", "Primary color"],
                ["background_color", "Background color"],
                ["accent_color", "Accent color"],
              ] as const).map(([key, label]) => (
                <label key={key} className="space-y-2 text-sm">
                  <span>{label}</span>
                  <span className="flex items-center gap-3 rounded-xl border border-border bg-black/20 p-2">
                    <input
                      type="color"
                      value={settings[key]}
                      onChange={(event) => update(key, event.target.value.toUpperCase())}
                      className="h-9 w-12 cursor-pointer rounded border-0 bg-transparent"
                      aria-label={label}
                    />
                    <span className="font-mono text-xs">{settings[key]}</span>
                  </span>
                </label>
              ))}
            </div>
          </section>

          <section className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <div className="flex items-center gap-2 font-semibold">
              <ImageUp className="text-primary" size={18} />
              Logo and favicon
            </div>
            <label className="block space-y-2 text-sm">
              <span>Upload Logo (PNG, JPEG, or WEBP; up to 2 MB)</span>
              <input
                type="file"
                accept="image/png,image/jpeg,image/webp"
                disabled={uploadingAsset}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) void uploadAsset("logo", file);
                  event.currentTarget.value = "";
                }}
                className="block w-full text-sm text-muted-foreground file:mr-3 file:rounded-lg file:border-0 file:bg-primary/15 file:px-3 file:py-2 file:text-sm file:font-medium file:text-primary"
              />
              {settings.logo_url && (
                <span className="flex items-center gap-3 text-xs text-muted-foreground">
                  <img src={settings.logo_url} alt="Current logo" className="h-10 w-10 rounded-lg object-contain" />
                  Logo selected; save settings to publish it.
                </span>
              )}
            </label>
            <label className="block space-y-2 text-sm">
              <span>Upload Favicon (PNG or ICO; up to 2 MB)</span>
              <input
                type="file"
                accept="image/png,image/x-icon,image/vnd.microsoft.icon"
                disabled={uploadingAsset}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) void uploadAsset("favicon", file);
                  event.currentTarget.value = "";
                }}
                className="block w-full text-sm text-muted-foreground file:mr-3 file:rounded-lg file:border-0 file:bg-primary/15 file:px-3 file:py-2 file:text-sm file:font-medium file:text-primary"
              />
              {settings.favicon_url && (
                <span className="flex items-center gap-3 text-xs text-muted-foreground">
                  <img src={settings.favicon_url} alt="Current favicon" className="h-8 w-8 object-contain" />
                  Favicon selected; save settings to publish it.
                </span>
              )}
            </label>
          </section>

          <section className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <div className="font-semibold">Owner Voice Presence</div>
            <p className="text-sm leading-6 text-muted-foreground">
              Wake listening is local to an active supported browser tab. It never replaces
              password or passkey authentication. A wake model must be present and marked enabled.
            </p>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={settings.voice_presence_enabled}
                onChange={(event) => update("voice_presence_enabled", event.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              <span>
                Enable Voice Presence
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                  Microphone capture starts only after an explicit browser activation and a valid
                  authenticated Owner session.
                </span>
              </span>
            </label>
            <OwnerWakeTestUtility />
            <SecureVoiceAccessPanel />
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={settings.voice_spoken_responses}
                onChange={(event) => update("voice_spoken_responses", event.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              <span>
                Speak Bhairav responses
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                  Uses the existing realtime voice/TTS pipeline.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={settings.voice_barge_in}
                onChange={(event) => update("voice_barge_in", event.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              <span>
                Allow interruption while Bhairav speaks
              </span>
            </label>
            <label className="block space-y-2 text-sm">
              <span>Wake sensitivity: {settings.voice_wake_sensitivity.toFixed(2)}</span>
              <input
                type="range"
                min="0.10"
                max="0.90"
                step="0.05"
                value={settings.voice_wake_sensitivity}
                onChange={(event) =>
                  update("voice_wake_sensitivity", Number(event.target.value))
                }
                className="w-full accent-[var(--brand-primary)]"
              />
              <span className="block text-xs leading-5 text-muted-foreground">
                Lower values activate more easily but may increase false activations. The selected
                sensitivity applies only to a compatible trained model.
              </span>
            </label>
          </section>

          <section className="space-y-4 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <div className="font-semibold">Public feature controls</div>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={settings.allow_public_paid_models}
                onChange={(event) => update("allow_public_paid_models", event.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              <span>
                Allow Paid Image Models for Public
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                  Requires a configured paid provider. When off, public images use the free
                  Pollinations endpoint.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={settings.show_public_orb}
                onChange={(event) => update("show_public_orb", event.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              <span>
                Show 3D Avatar in Public Chat
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                  Display Bhairav’s animated avatar on the empty public chat screen.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={settings.allow_public_voice}
                onChange={(event) => update("allow_public_voice", event.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              <span>
                Enable realtime voice conversations for public accounts
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                  Public voice requires sign-in, microphone permission, and the configured
                  realtime provider. Free sessions are limited to five minutes.
                </span>
              </span>
            </label>
          </section>

          <section className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <div className="font-semibold">Model Configuration</div>
            <p className="text-sm leading-6 text-muted-foreground">
              Choose a configured model for new chats, or leave automatic routing enabled.
            </p>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={modelConfig.model_source === "LOCAL"}
                onChange={(event) =>
                  updateModelConfig(
                    "model_source",
                    event.target.checked ? "LOCAL" : "CLOUD",
                  )
                }
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              <span>
                <span className="block font-medium">Use Local Model (Private &amp; Free)</span>
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                  Route new chats to the local Ollama model named bhairav-local.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={modelConfig.enable_pii_masking}
                onChange={(event) =>
                  updateModelConfig("enable_pii_masking", event.target.checked)
                }
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              <span>
                <span className="block font-medium">Enable PII Masking for External LLMs</span>
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                  Mask phone numbers, email addresses, names, bank accounts, and cards before cloud model calls.
                </span>
              </span>
            </label>
            <label className="block space-y-2 text-sm">
              <span>Public Chat default model</span>
              <select
                value={modelConfig.public_model ?? ""}
                onChange={(event) => updateModelConfig("public_model", event.target.value || null)}
                className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5"
              >
                <option value="">Select a model</option>
                {modelConfig.available_models
                  .filter((model) => model.provider === "google" || model.provider === "groq")
                  .map((model) => (
                    <option key={model.id} value={model.id}>
                      {model.provider} / {model.model}
                    </option>
                  ))}
              </select>
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={modelConfig.use_public_default}
                onChange={(event) => updateModelConfig("use_public_default", event.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              Use Default Model for Public Chat
            </label>
            <label className="block space-y-2 text-sm">
              <span>Owner Chat default model</span>
              <select
                value={modelConfig.owner_model ?? ""}
                onChange={(event) => updateModelConfig("owner_model", event.target.value || null)}
                className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5"
              >
                <option value="">Select a model</option>
                {modelConfig.available_models.map((model) => (
                  <option key={model.id} value={model.id}>
                    {model.provider} / {model.model}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-start gap-3 text-sm">
              <input
                type="checkbox"
                checked={modelConfig.use_owner_default}
                onChange={(event) => updateModelConfig("use_owner_default", event.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--brand-primary)]"
              />
              Use Default Model for Owner Chat
            </label>
            {modelConfig.available_models.length === 0 && (
              <p className="text-sm text-amber-300">
                No model API keys are configured. Add provider credentials before selecting a model.
              </p>
            )}
            <button
              type="button"
              disabled={savingModels}
              onClick={() => void saveModels()}
              className="inline-flex items-center gap-2 rounded-xl border border-primary/40 px-4 py-2.5 text-sm font-semibold text-primary disabled:opacity-60"
            >
              {savingModels ? <LoaderCircle className="animate-spin" size={16} /> : <Check size={16} />}
              {savingModels ? "Saving…" : "Save model configuration"}
            </button>
          </section>

          <section className="space-y-5 rounded-2xl border border-border bg-card/60 p-5 sm:p-7">
            <div className="font-semibold">Public promotion</div>
            <label className="flex items-center gap-3 text-sm">
              <input
                type="checkbox"
                checked={settings.promo_is_active}
                onChange={(event) => update("promo_is_active", event.target.checked)}
                className="h-4 w-4 accent-[var(--brand-primary)]"
              />
              Display this promotion on the public landing page
            </label>
            <label className="block space-y-2 text-sm">
              <span>Banner text</span>
              <textarea
                maxLength={500}
                rows={2}
                value={settings.promo_content ?? ""}
                onChange={(event) => update("promo_content", event.target.value || null)}
                className="w-full resize-y rounded-xl border border-border bg-black/20 px-3 py-2.5 outline-none focus:border-primary"
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span>Banner destination URL (HTTPS)</span>
              <input
                type="url"
                value={settings.promo_target_url ?? ""}
                onChange={(event) => update("promo_target_url", event.target.value || null)}
                placeholder="https://example.com"
                className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5 outline-none focus:border-primary"
              />
            </label>
            <label className="block space-y-2 text-sm">
              <span>Promotional video URL (HTTPS)</span>
              <input
                type="url"
                value={settings.promo_video_url ?? ""}
                onChange={(event) => update("promo_video_url", event.target.value || null)}
                placeholder="https://example.com/promo.mp4"
                className="w-full rounded-xl border border-border bg-black/20 px-3 py-2.5 outline-none focus:border-primary"
              />
            </label>
            <p className="text-xs leading-5 text-muted-foreground">
              Provide a direct, browser-playable video URL. You can use banner text, a video, or both.
            </p>
          </section>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-2 rounded-xl bg-primary px-5 py-3 text-sm font-semibold text-slate-950 transition hover:brightness-110 disabled:opacity-60"
            >
              {saving ? <LoaderCircle className="animate-spin" size={16} /> : <Check size={16} />}
              {saving ? "Saving…" : "Save settings"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
