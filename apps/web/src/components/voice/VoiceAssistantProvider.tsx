"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { useVoiceAssistant, type VoiceAssistantStatus } from "@/hooks/useVoiceAssistant";
import { useWakeWord } from "@/hooks/useWakeWord";
import { useSpeechRecognition } from "@/hooks/useSpeechRecognition";
import {
  fetchOwnerVoiceAccessStatus,
  fetchCurrentUser,
  fetchOwnerBranding,
  resolveActiveTenantId,
  verifyOwnerVoiceAccess,
} from "@/lib/api";

type AlwaysListeningStatus =
  | "idle"
  | "wake-word"
  | "wake-word-speech"
  | "wake-word-capturing"
  | "wake-word-starting"
  | VoiceAssistantStatus;

interface VoiceAssistantContextValue {
  enabled: boolean;
  wakePhrase: string | null;
  status: AlwaysListeningStatus;
  error: string | null;
  notice: string | null;
  analyser: AnalyserNode | null;
  toggle: () => void;
}

const VoiceAssistantContext = createContext<VoiceAssistantContextValue | null>(null);

export function VoiceAssistantProvider({ children }: { children: ReactNode }): React.JSX.Element {
  const [enabled, setEnabled] = useState(false);
  const [status, setStatus] = useState<AlwaysListeningStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [wakeSensitivity, setWakeSensitivity] = useState(0.5);
  const enabledRef = useRef(false);
  const voice = useVoiceAssistant();
  const privateSpeech = useSpeechRecognition();
  const { stop: stopVoice } = voice;
  const voiceRef = useRef(voice);
  voiceRef.current = voice;

  const restartWakeWord = useCallback(async (): Promise<void> => {
    if (!enabledRef.current) return;
    setStatus("wake-word-starting");
    await wakeWordRef.current?.start();
  }, []);

  const onUtterance = useCallback((_utterancePcm16: Int16Array): void => {
    void (async () => {
      if (!enabledRef.current) return;
      setError(null);
      setNotice(null);
      try {
        const accessStatus = await fetchOwnerVoiceAccessStatus();
        if (!accessStatus.registered || !accessStatus.enabled) {
          setError("Secure Voice Access is not registered. Complete setup in Owner Settings.");
          setStatus("idle");
          await restartWakeWord();
          return;
        }

        if ("speechSynthesis" in window) {
          window.speechSynthesis.cancel();
          window.speechSynthesis.speak(
            new SpeechSynthesisUtterance("I'm here. Please say your private access sentence."),
          );
        }
        setStatus("wake-word-capturing");
        await privateSpeech.startCapture(async (privateSentence) => {
          try {
            setStatus("connecting");
            const permit = await verifyOwnerVoiceAccess(privateSentence);
            const tenantId = await resolveActiveTenantId();
            await voiceRef.current.start(tenantId, {
              voiceAccessPermit: permit.permit,
              onComplete: () => void restartWakeWord(),
              onError: (message) => {
                setError(message);
                if (enabledRef.current) void restartWakeWord();
              },
            });
          } catch (reason: unknown) {
            setError(
              reason instanceof Error
                ? reason.message
                : "Private voice verification was unsuccessful.",
            );
            setStatus("idle");
            if (enabledRef.current) await restartWakeWord();
          }
        });
      } catch (reason: unknown) {
        setError(reason instanceof Error ? reason.message : "Owner voice access could not start.");
        setStatus("idle");
        if (enabledRef.current) await restartWakeWord();
      }
    })();
  }, [restartWakeWord, privateSpeech]);

  const wakeWord = useWakeWord(onUtterance, wakeSensitivity);
  const { start: startWakeWord, stop: stopWakeWord } = wakeWord;
  const wakeWordRef = useRef(wakeWord);
  wakeWordRef.current = wakeWord;

  useEffect(() => {
    enabledRef.current = enabled;
    if (enabled) {
      setError(null);
      setStatus("wake-word-starting");
      void startWakeWord();
    } else {
      void stopWakeWord();
      stopVoice();
      setStatus("idle");
      setError(null);
    }
  }, [enabled, startWakeWord, stopVoice, stopWakeWord]);

  useEffect(() => {
    if (!enabled || !wakeWord.isMonitoring) return;
    setStatus(
      wakeWord.isCapturingUtterance
        ? "wake-word-capturing"
        : wakeWord.isSpeechDetected
          ? "wake-word-speech"
          : "wake-word",
    );
  }, [
    enabled,
    wakeWord.isCapturingUtterance,
    wakeWord.isMonitoring,
    wakeWord.isSpeechDetected,
  ]);

  useEffect(() => {
    const showApprovalNotice = (event: Event): void => {
      const detail = (event as CustomEvent<string>).detail;
      setNotice(detail || "A voice-requested action is waiting for approval.");
    };
    const showVoiceNotice = (event: Event): void => {
      const detail = (event as CustomEvent<string>).detail;
      setNotice(detail || "I didn't catch that. Please try again.");
    };
    window.addEventListener("bhairav-voice-approval-required", showApprovalNotice);
    window.addEventListener("bhairav-voice-notice", showVoiceNotice);
    return () => {
      window.removeEventListener("bhairav-voice-approval-required", showApprovalNotice);
      window.removeEventListener("bhairav-voice-notice", showVoiceNotice);
    };
  }, []);

  useEffect(() => {
    if (voice.status !== "idle") setStatus(voice.status);
  }, [voice.status]);

  useEffect(() => {
    if (wakeWord.error) {
      setError(wakeWord.error);
      setStatus("idle");
    }
  }, [wakeWord.error]);

  useEffect(() => {
    if (privateSpeech.error) {
      setError(privateSpeech.error);
      setStatus("idle");
    }
  }, [privateSpeech.error]);

  const toggle = useCallback((): void => {
    if (enabledRef.current) {
      setEnabled(false);
      return;
    }
    void (async () => {
      try {
        const user = await fetchCurrentUser();
        if (user.role !== "OWNER") {
          setError("Bhairav Voice Presence is available to the Owner only.");
          return;
        }
        const settings = await fetchOwnerBranding();
        if (!settings.voice_presence_enabled) {
          setError("Voice Presence is disabled in Owner settings.");
          return;
        }
        setWakeSensitivity(settings.voice_wake_sensitivity);
        setEnabled(true);
      } catch (reason: unknown) {
        setError(
          reason instanceof Error
            ? reason.message
            : "Owner authentication is required for Voice Presence.",
        );
      }
    })();
  }, []);

  return (
    <VoiceAssistantContext.Provider
      value={{
        enabled,
        status,
        error: error ?? voice.error,
        notice,
        wakePhrase: wakeWord.wakePhrase,
        analyser: voice.analyser,
        toggle,
      }}
    >
      {children}
    </VoiceAssistantContext.Provider>
  );
}

export function useVoiceAssistantContext(): VoiceAssistantContextValue {
  const value = useContext(VoiceAssistantContext);
  if (!value) {
    throw new Error("useVoiceAssistantContext must be used within VoiceAssistantProvider.");
  }
  return value;
}
