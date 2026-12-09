"use client";

import { Mic, MicOff } from "lucide-react";

import { useVoiceAssistantContext } from "@/components/voice/VoiceAssistantProvider";

const STATUS_LABELS: Record<string, string> = {
  idle: "Off",
  "wake-word": "Listening for the configured wake phrase",
  "wake-word-speech": "Speech detected — waiting for the configured wake phrase",
  "wake-word-capturing": "Capturing your command...",
  "wake-word-starting": "Starting wake-word listener...",
  connecting: "Starting voice assistant",
  listening: "Listening for your command",
  processing: "Processing...",
  speaking: "Speaking",
};

export function AlwaysListeningToggle(): React.JSX.Element {
  const { enabled, status, error, notice, wakePhrase, toggle } = useVoiceAssistantContext();
  const listeningLabel = wakePhrase
    ? `Listening for “${wakePhrase}”`
    : "Wake-word model unavailable";
  const statusLabels: Record<string, string> = {
    ...STATUS_LABELS,
    "wake-word": listeningLabel,
    "wake-word-speech": wakePhrase
      ? `Speech detected — waiting for “${wakePhrase}”`
      : "Speech detected — wake-word model unavailable",
  };

  return (
    <div className="flex flex-col items-start gap-1">
      <button
        type="button"
        onClick={toggle}
        aria-pressed={enabled}
        className={`inline-flex items-center gap-2 rounded-lg border px-4 py-2 text-sm font-medium transition-colors ${
          enabled
            ? "border-sky-400/40 bg-sky-400/10 text-sky-200 shadow-[0_0_24px_rgba(56,189,248,0.12)]"
            : "border-border bg-white/[0.03] text-muted-foreground hover:text-foreground"
        }`}
      >
        {enabled ? <Mic size={16} /> : <MicOff size={16} />}
        Always Listening: {enabled ? "On" : "Off"}
        {enabled && (
          <span
            aria-hidden="true"
            className={`h-2 w-2 rounded-full ${
              status === "processing" || status === "speaking"
                ? "animate-pulse bg-sky-300"
                : "bg-sky-400"
            }`}
          />
        )}
      </button>
      {enabled && (
        <p aria-live="polite" className="text-xs text-sky-200/80">
          {statusLabels[status] ?? "Voice assistant active"}
        </p>
      )}
      {error && (
        <p role="alert" className="max-w-sm text-xs text-red-300">
          {error} Push-to-talk remains available in Chat.
        </p>
      )}
      {notice && (
        <p role="status" className="max-w-sm text-xs text-amber-200">
          {notice}
        </p>
      )}
    </div>
  );
}
