"use client";

import { useCallback, useEffect, useRef, useState } from "react";

interface SpeechRecognitionAlternativeLike {
  readonly transcript: string;
}

interface SpeechRecognitionResultLike {
  readonly isFinal: boolean;
  readonly length: number;
  readonly 0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  readonly resultIndex: number;
  readonly results: {
    readonly length: number;
    readonly [index: number]: SpeechRecognitionResultLike;
  };
}

interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  processLocally?: boolean;
  onend: (() => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

interface SpeechRecognitionConstructor {
  new(): SpeechRecognitionLike;
  available?(options: {
    langs: string[];
    processLocally: boolean;
  }): Promise<"available" | "downloadable" | "downloading" | "unavailable">;
}

declare global {
  interface Window {
    SpeechRecognition?: SpeechRecognitionConstructor;
    webkitSpeechRecognition?: SpeechRecognitionConstructor;
  }
}

function appendTranscript(base: string, finalText: string, interimText: string): string {
  const addition = `${finalText}${interimText ? ` ${interimText}` : ""}`.trim();
  if (!addition) return base;
  return `${base}${base && !/\s$/.test(base) ? " " : ""}${addition}`;
}

export function useSpeechRecognition(): {
  supported: boolean;
  listening: boolean;
  error: string | null;
  start: (currentText: string, onChange: (text: string) => void) => void;
  startCapture: (onFinal: (text: string) => void) => Promise<void>;
  stop: () => void;
} {
  const [supported, setSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const baseTextRef = useRef("");
  const finalTextRef = useRef("");
  const onChangeRef = useRef<(text: string) => void>(() => undefined);
  const onFinalRef = useRef<(text: string) => void>(() => undefined);
  const captureTimeoutRef = useRef<number | null>(null);

  useEffect(() => {
    setSupported(Boolean(window.SpeechRecognition || window.webkitSpeechRecognition));
    return () => {
      recognitionRef.current?.abort();
      if (captureTimeoutRef.current !== null) window.clearTimeout(captureTimeoutRef.current);
    };
  }, []);

  const stop = useCallback(() => {
    recognitionRef.current?.stop();
  }, []);

  const startCapture = useCallback(
    async (onFinal: (text: string) => void): Promise<void> => {
      const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!Recognition) {
        setError(
          "Secure spoken verification is unavailable on this browser. Enter your private sentence securely or continue with your passkey.",
        );
        return;
      }
      recognitionRef.current?.abort();
      setError(null);
      try {
        const lang = navigator.language || "en-IN";
        if (Recognition.available) {
          const availability = await Recognition.available({
            langs: [lang],
            processLocally: true,
          });
          if (availability !== "available") {
            setError(
              "Secure spoken verification is unavailable on this browser. Enter your private sentence securely or continue with your passkey.",
            );
            return;
          }
        } else {
          setError(
            "Secure local spoken verification could not be confirmed. Enter your private sentence securely or continue with your passkey.",
          );
          return;
        }

        const recognition = new Recognition();
        recognition.continuous = false;
        recognition.interimResults = false;
        recognition.lang = lang;
        recognition.processLocally = true;
        finalTextRef.current = "";
        onFinalRef.current = onFinal;
        recognitionRef.current = recognition;
        setListening(true);

        recognition.onresult = (event) => {
          for (let index = event.resultIndex; index < event.results.length; index += 1) {
            const result = event.results[index];
            if (result?.isFinal) {
              finalTextRef.current +=
                `${finalTextRef.current ? " " : ""}${result[0]?.transcript.trim() ?? ""}`;
            }
          }
        };
        recognition.onerror = (event) => {
          const messages: Record<string, string> = {
            "not-allowed": "Microphone permission was denied. Allow microphone access and retry.",
            "service-not-allowed": "Secure local speech recognition is blocked by this browser or device.",
            "no-speech": "No private sentence was detected. Try again.",
            network:
              "Secure local spoken verification is unavailable. Enter your private sentence securely.",
          };
          setError(messages[event.error] || "Secure spoken verification failed.");
          setListening(false);
          recognitionRef.current = null;
        };
        recognition.onend = () => {
          if (captureTimeoutRef.current !== null) {
            window.clearTimeout(captureTimeoutRef.current);
            captureTimeoutRef.current = null;
          }
          setListening(false);
          if (recognitionRef.current === recognition) {
            recognitionRef.current = null;
            const text = finalTextRef.current.trim();
            finalTextRef.current = "";
            if (text) onFinalRef.current(text);
          }
        };

        try {
          recognition.start();
          captureTimeoutRef.current = window.setTimeout(() => {
            recognition.abort();
            setListening(false);
            setError("Private sentence capture timed out.");
            recognitionRef.current = null;
          }, 12_000);
        } catch (reason: unknown) {
          recognitionRef.current = null;
          setListening(false);
          setError(reason instanceof Error ? reason.message : "Could not start secure speech recognition.");
        }
      } catch (reason: unknown) {
        setListening(false);
        setError(
          reason instanceof Error
            ? reason.message
            : "Could not confirm secure local speech recognition.",
        );
      }
    },
    [],
  );

  const start = useCallback(
    (currentText: string, onChange: (text: string) => void) => {
      const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!Recognition) {
        setError("Live speech typing is not supported in this browser. Try Chrome or Edge.");
        return;
      }
      recognitionRef.current?.abort();
      const recognition = new Recognition();
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.lang = navigator.language || "en-IN";
      recognition.processLocally = true;
      baseTextRef.current = currentText;
      finalTextRef.current = "";
      onChangeRef.current = onChange;
      setError(null);
      setListening(true);
      recognitionRef.current = recognition;

      recognition.onresult = (event) => {
        let interim = "";
        for (let index = event.resultIndex; index < event.results.length; index += 1) {
          const result = event.results[index];
          const transcript = result?.[0]?.transcript ?? "";
          if (result?.isFinal) {
            finalTextRef.current += `${finalTextRef.current ? " " : ""}${transcript.trim()}`;
          } else {
            interim += transcript;
          }
        }
        onChangeRef.current(
          appendTranscript(baseTextRef.current, finalTextRef.current, interim.trim()),
        );
      };
      recognition.onerror = (event) => {
        const messages: Record<string, string> = {
          "not-allowed": "Microphone permission was denied. Allow microphone access and retry.",
          "service-not-allowed": "Speech recognition is blocked by this browser or device.",
          "no-speech": "No speech was detected. Try again.",
          network: "Speech recognition needs a network connection in this browser.",
        };
        setError(messages[event.error] || `Speech recognition failed (${event.error}).`);
        setListening(false);
        recognitionRef.current = null;
      };
      recognition.onend = () => {
        onChangeRef.current(
          appendTranscript(baseTextRef.current, finalTextRef.current, ""),
        );
        setListening(false);
        if (recognitionRef.current === recognition) recognitionRef.current = null;
      };

      try {
        recognition.start();
      } catch (reason: unknown) {
        recognitionRef.current = null;
        setListening(false);
        setError(reason instanceof Error ? reason.message : "Could not start speech recognition.");
      }
    },
    [],
  );

  return { supported, listening, error, start, startCapture, stop };
}
