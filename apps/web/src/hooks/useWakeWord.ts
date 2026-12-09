"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type WakeWordEngine from "openwakeword-wasm-browser";

const MODEL_PATH = "/models";
const WASM_PATH = "/onnxruntime/";

interface WakeWordState {
  isListening: boolean;
  wakePhrase: string | null;
  isMonitoring: boolean;
  isSpeechDetected: boolean;
  isCapturingUtterance: boolean;
  isStarting: boolean;
  error: string | null;
  start: () => Promise<void>;
  stop: () => Promise<void>;
}

interface WakeWordMetadata {
  enabled: boolean;
  engine: string;
  phrase: string | null;
  keyword: string | null;
  keyword: string | null;
  model_file: string | null;
  model_format: string;
  engine_model_file: string;
  model_checksum: string | null;
  engine_model_checksum: string | null;
  language: string;
  target_platform: string;
  model_version: string | null;
  license_reference: string;
  status: string;
}

async function sha256OfUrl(url: string): Promise<string> {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error(`Required wake model asset could not be loaded: ${url}`);
  const digest = await crypto.subtle.digest("SHA-256", await response.arrayBuffer());
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

function pcmRms(samples: Int16Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (const sample of samples) sum += (sample / 32768) ** 2;
  return Math.sqrt(sum / samples.length);
}

function isMediaStream(value: unknown): value is MediaStream {
  return (
    typeof value === "object" &&
    value !== null &&
    "getTracks" in value &&
    typeof value.getTracks === "function"
  );
}

function resampleToPcm16(samples: Float32Array, sourceRate: number): Int16Array {
  const ratio = sourceRate / 16_000;
  const outputLength = Math.floor(samples.length / ratio);
  const pcm = new Int16Array(outputLength);
  for (let index = 0; index < outputLength; index += 1) {
    const start = Math.floor(index * ratio);
    const end = Math.min(Math.floor((index + 1) * ratio), samples.length);
    let sum = 0;
    for (let sampleIndex = start; sampleIndex < end; sampleIndex += 1) {
      sum += samples[sampleIndex] ?? 0;
    }
    const sample = end > start ? sum / (end - start) : 0;
    pcm[index] = Math.max(-1, Math.min(1, sample)) * (sample < 0 ? 32768 : 32767);
  }
  return pcm;
}

function appendSamples(left: Int16Array, right: Int16Array): Int16Array {
  const combined = new Int16Array(left.length + right.length);
  combined.set(left);
  combined.set(right, left.length);
  return combined;
}

function isResumableAudioContext(value: unknown): value is AudioContext {
  return typeof AudioContext !== "undefined" && value instanceof AudioContext;
}

function errorMessage(reason: unknown): string {
  return reason instanceof Error ? reason.message : "Unknown wake-word initialization error.";
}

export function useWakeWord(
  onUtterance?: (pcm16: Int16Array) => void,
  detectionThreshold = 0.5,
): WakeWordState {
  const [isListening, setIsListening] = useState(false);
  const [wakePhrase, setWakePhrase] = useState<string | null>(null);
  const [isMonitoring, setIsMonitoring] = useState(false);
  const [isSpeechDetected, setIsSpeechDetected] = useState(false);
  const [isCapturingUtterance, setIsCapturingUtterance] = useState(false);
  const [isStarting, setIsStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const releaseRef = useRef<(() => Promise<void>) | null>(null);
  const mountedRef = useRef(true);
  const onUtteranceRef = useRef(onUtterance);
  const startRequestRef = useRef(0);
  const captureActiveRef = useRef(false);
  const preRollRef = useRef<Int16Array[]>([]);
  const utteranceRef = useRef<Int16Array[]>([]);
  const pendingPcmRef = useRef(new Int16Array(0));
  const captureFrameCountRef = useRef(0);
  const captureSourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const captureWorkletRef = useRef<AudioWorkletNode | null>(null);
  const captureMuteRef = useRef<GainNode | null>(null);

  useEffect(() => {
    onUtteranceRef.current = onUtterance;
  }, [onUtterance]);

  const stop = useCallback(async (): Promise<void> => {
    startRequestRef.current += 1;
    const release = releaseRef.current;
    releaseRef.current = null;
    if (mountedRef.current) {
      setIsMonitoring(false);
      setIsSpeechDetected(false);
      setIsCapturingUtterance(false);
      setIsListening(false);
    }
    try {
      await release?.();
    } catch (reason: unknown) {
      if (mountedRef.current) {
        setError(`Could not stop the local wake-word listener: ${errorMessage(reason)}`);
      }
    } finally {
      if (mountedRef.current) {
        setIsStarting(false);
      }
    }
  }, []);

  const start = useCallback(async (): Promise<void> => {
    const requestId = ++startRequestRef.current;
    setError(null);
    setIsMonitoring(false);
    setIsSpeechDetected(false);
    setIsCapturingUtterance(false);
    setIsListening(false);
    setIsStarting(true);
    captureActiveRef.current = false;
    preRollRef.current = [];
    utteranceRef.current = [];
    pendingPcmRef.current = new Int16Array(0);
    captureFrameCountRef.current = 0;

    let engine: WakeWordEngine | null = null;
    let cleanup: (() => Promise<void>) | null = null;

    try {
      if (
        typeof window === "undefined" ||
        typeof WebAssembly === "undefined" ||
        typeof window.AudioContext !== "function" ||
        typeof window.AudioWorkletNode !== "function" ||
        !navigator.mediaDevices?.getUserMedia
      ) {
        throw new Error(
          "This browser does not support local wake-word listening. Use Chat's push-to-talk button instead.",
        );
      }

      const metadataResponse = await fetch("/models/wake-word.json", { cache: "no-store" });
      if (!metadataResponse.ok) {
        throw new Error("The wake-word model configuration could not be loaded.");
      }
      const metadata = await metadataResponse.json() as WakeWordMetadata;
      if (
        !metadata.enabled ||
        !metadata.phrase ||
        !metadata.model_file ||
        (metadata.engine !== "porcupine" &&
          metadata.engine !== "openwakeword-wasm-browser" &&
          metadata.engine !== "sherpa_onnx")
      ) {
        throw new Error(
          metadata.status ||
            "Hey Bhairav wake-word inference is unavailable until a compatible trained model is configured.",
        );
      }
      setWakePhrase(metadata.phrase);

      if (metadata.engine === "porcupine") {
        if (
          metadata.model_format !== "ppn" ||
          metadata.target_platform !== "web-wasm" ||
          !metadata.engine_model_file
        ) {
          throw new Error(
            "Porcupine wake configuration must specify a Web (WASM) .ppn keyword and matching .pv engine model.",
          );
        }
        const accessKey = process.env.NEXT_PUBLIC_PICOVOICE_ACCESS_KEY;
        if (!accessKey) {
          throw new Error(
            "Voice wake is configured but NEXT_PUBLIC_PICOVOICE_ACCESS_KEY is missing.",
          );
        }

        const keywordUrl = `/models/${metadata.model_file}`;
        const engineModelUrl = `/models/${metadata.engine_model_file}`;
        if (metadata.model_checksum) {
          const actualKeywordChecksum = await sha256OfUrl(keywordUrl);
          if (actualKeywordChecksum !== metadata.model_checksum.toLowerCase()) {
            throw new Error("The Hey Bhairav keyword model checksum does not match the configuration.");
          }
        } else {
          await fetch(keywordUrl, { cache: "no-store" }).then((response) => {
            if (!response.ok) throw new Error("The Hey Bhairav .ppn model could not be loaded.");
          });
        }
        if (metadata.engine_model_checksum) {
          const actualEngineChecksum = await sha256OfUrl(engineModelUrl);
          if (actualEngineChecksum !== metadata.engine_model_checksum.toLowerCase()) {
            throw new Error("The Porcupine engine model checksum does not match the configuration.");
          }
        } else {
          await fetch(engineModelUrl, { cache: "no-store" }).then((response) => {
            if (!response.ok) throw new Error("The Porcupine .pv engine model could not be loaded.");
          });
        }

        const [{ Porcupine }, { WebVoiceProcessor }] = await Promise.all([
          import("@picovoice/porcupine-web"),
          import("@picovoice/web-voice-processor"),
        ]);

        let porcupineHandle: Awaited<ReturnType<typeof Porcupine.create>> | null = null;
        porcupineHandle = await Porcupine.create(
          accessKey,
          {
            publicPath: keywordUrl,
            label: metadata.phrase,
            sensitivity: detectionThreshold,
          },
          () => {
            if (
              mountedRef.current &&
              startRequestRef.current === requestId &&
              !captureActiveRef.current
            ) {
              captureActiveRef.current = true;
              utteranceRef.current = preRollRef.current.map((frame) => frame.slice());
              captureFrameCountRef.current = utteranceRef.current.length;
              setIsListening(true);
              setIsCapturingUtterance(true);
            }
          },
          { publicPath: engineModelUrl, forceWrite: true, version: 1 },
          {
            processErrorCallback: (reason) => {
              if (mountedRef.current && startRequestRef.current === requestId) {
                setError(`Porcupine wake processing failed: ${String(reason)}`);
                void stop();
              }
            },
          },
        );

        let silentFrames = 0;
        let speakingFrames = 0;
        const finishPorcupineUtterance = (): void => {
          if (!captureActiveRef.current) return;
          captureActiveRef.current = false;
          const samples = new Int16Array(
            utteranceRef.current.reduce((total, frame) => total + frame.length, 0),
          );
          let offset = 0;
          for (const frame of utteranceRef.current) {
            samples.set(frame, offset);
            offset += frame.length;
          }
          void (async () => {
            await stop();
            if (mountedRef.current) onUtteranceRef.current?.(samples);
          })();
        };
        const captureEngine = {
          postMessage: (event: MessageEvent<Int16Array>) => {
            if (event.data instanceof Int16Array) {
              const frame = event.data;
              preRollRef.current.push(frame.slice());
              if (preRollRef.current.length > 12) preRollRef.current.shift();
              if (!captureActiveRef.current) return;
              utteranceRef.current.push(frame.slice());
              captureFrameCountRef.current += 1;
              const rms = pcmRms(frame);
              if (rms >= 0.018) {
                speakingFrames += 1;
                silentFrames = 0;
              } else if (speakingFrames > 0) {
                silentFrames += 1;
                if (silentFrames >= 15) {
                  finishPorcupineUtterance();
                }
              }
              if (captureFrameCountRef.current >= 625) {
                finishPorcupineUtterance();
              }
            }
          },
        };

        cleanup = async (): Promise<void> => {
          await WebVoiceProcessor.reset();
          await porcupineHandle?.release();
          porcupineHandle = null;
          if (releaseRef.current === cleanup) releaseRef.current = null;
        };
        releaseRef.current = cleanup;

        await WebVoiceProcessor.subscribe([porcupineHandle, captureEngine]);
        if (!mountedRef.current || startRequestRef.current !== requestId) {
          await cleanup();
          return;
        }
        setIsMonitoring(true);
        return;
      }

      if (metadata.engine === "sherpa_onnx") {
        if (
          metadata.model_format !== "sherpaw-preload" ||
          metadata.target_platform !== "web-wasm-worker" ||
          !metadata.keyword
        ) {
          throw new Error(
            "Sherpa-ONNX metadata must specify a Sherpaw preload pack and keyword label.",
          );
        }
        throw new Error(
          "Sherpa-ONNX is staged for experimental validation, but no verified Hey Bhairav keyword tokens are configured.",
        );
      }

      if (metadata.engine === "openwakeword-wasm-browser" && !metadata.keyword) {
        throw new Error("OpenWakeWord metadata must specify a compatible local keyword.");
      }
      const openWakeKeyword = metadata.keyword;
      const openWakeModelFile = metadata.model_file;
      if (!openWakeKeyword || !openWakeModelFile) {
        throw new Error("OpenWakeWord metadata is incomplete.");
      }

      const [{ default: WakeWordEngine }, ort] = await Promise.all([
        import("openwakeword-wasm-browser"),
        import("onnxruntime-web"),
      ]);
      ort.env.wasm.wasmPaths = WASM_PATH;
      engine = new WakeWordEngine({
        baseAssetUrl: MODEL_PATH,
        ortWasmPath: WASM_PATH,
        keywords: [openWakeKeyword],
        modelFiles: { [openWakeKeyword]: openWakeModelFile },
        detectionThreshold,
        cooldownMs: 2000,
      });

      const activeEngine = engine;
      let finishUtterance = (): void => undefined;
      const unsubscribeDetection = activeEngine.on("detect", () => {
        if (
          mountedRef.current &&
          startRequestRef.current === requestId &&
          !captureActiveRef.current
        ) {
          captureActiveRef.current = true;
          utteranceRef.current = preRollRef.current.map((frame) => frame.slice());
          captureFrameCountRef.current = utteranceRef.current.length;
          setIsListening(true);
          setIsCapturingUtterance(true);
        }
      });
      const unsubscribeSpeechStart = activeEngine.on("speech-start", () => {
        if (mountedRef.current && startRequestRef.current === requestId) {
          setIsSpeechDetected(true);
        }
      });
      const unsubscribeSpeechEnd = activeEngine.on("speech-end", () => {
        if (mountedRef.current && startRequestRef.current === requestId) {
          setIsSpeechDetected(false);
          if (captureActiveRef.current) finishUtterance();
        }
      });
      const unsubscribeError = activeEngine.on("error", (reason: unknown) => {
        if (mountedRef.current && startRequestRef.current === requestId) {
          setError(`Wake-word audio processing failed: ${errorMessage(reason)}`);
          void stop();
        }
      });

      cleanup = async (): Promise<void> => {
        unsubscribeDetection();
        unsubscribeSpeechStart();
        unsubscribeSpeechEnd();
        unsubscribeError();
        if (captureWorkletRef.current) captureWorkletRef.current.port.onmessage = null;
        captureWorkletRef.current?.disconnect();
        captureSourceRef.current?.disconnect();
        captureMuteRef.current?.disconnect();
        captureWorkletRef.current = null;
        captureSourceRef.current = null;
        captureMuteRef.current = null;
        if (releaseRef.current === cleanup) releaseRef.current = null;
        await activeEngine.stop();
      };
      releaseRef.current = cleanup;

      finishUtterance = (): void => {
        if (!captureActiveRef.current) return;
        captureActiveRef.current = false;
        const tail = pendingPcmRef.current;
        if (tail.length > 0) {
          const finalFrame = new Int16Array(512);
          finalFrame.set(tail);
          utteranceRef.current.push(finalFrame);
          pendingPcmRef.current = new Int16Array(0);
        }
        const samples = new Int16Array(
          utteranceRef.current.reduce((total, frame) => total + frame.length, 0),
        );
        let offset = 0;
        for (const frame of utteranceRef.current) {
          samples.set(frame, offset);
          offset += frame.length;
        }
        void (async () => {
          await stop();
          if (mountedRef.current) onUtteranceRef.current?.(samples);
        })();
      };

      await activeEngine.load();
      if (!mountedRef.current || startRequestRef.current !== requestId) {
        await cleanup();
        return;
      }

      await activeEngine.start();
      if (!mountedRef.current || startRequestRef.current !== requestId) {
        await cleanup();
        return;
      }
      const audioContext: unknown = Reflect.get(activeEngine, "_audioContext");
      if (!isResumableAudioContext(audioContext)) {
        throw new Error("The wake-word engine did not initialize its microphone audio context.");
      }
      if (audioContext.state !== "running") await audioContext.resume();
      if (audioContext.state !== "running") {
        throw new Error("The microphone audio context is suspended. Allow audio and try again.");
      }
      const mediaStream: unknown = Reflect.get(activeEngine, "_mediaStream");
      if (!isMediaStream(mediaStream)) {
        throw new Error("The wake-word engine did not provide its microphone stream.");
      }
      await audioContext.audioWorklet.addModule("/audio/pcm16-capture.js");
      const captureSource = audioContext.createMediaStreamSource(mediaStream);
      const captureWorklet = new AudioWorkletNode(audioContext, "pcm16-capture");
      const captureMute = audioContext.createGain();
      captureMute.gain.value = 0;
      captureSource.connect(captureWorklet);
      captureWorklet.connect(captureMute);
      captureMute.connect(audioContext.destination);
      captureWorklet.port.onmessage = (event: MessageEvent<Float32Array>) => {
        if (!(event.data instanceof Float32Array)) return;
        const converted = resampleToPcm16(event.data, audioContext.sampleRate);
        const combined = appendSamples(pendingPcmRef.current, converted);
        let offset = 0;
        while (combined.length - offset >= 512) {
          const frame = combined.slice(offset, offset + 512);
          offset += 512;
          preRollRef.current.push(frame);
          if (preRollRef.current.length > 12) preRollRef.current.shift();
          if (captureActiveRef.current) {
            utteranceRef.current.push(frame);
            captureFrameCountRef.current += 1;
            if (captureFrameCountRef.current >= 625) finishUtterance();
          }
        }
        pendingPcmRef.current = combined.slice(offset);
      };
      captureSourceRef.current = captureSource;
      captureWorkletRef.current = captureWorklet;
      captureMuteRef.current = captureMute;
      setIsMonitoring(true);
    } catch (reason: unknown) {
      if (cleanup && releaseRef.current === cleanup) {
        releaseRef.current = null;
        try {
          await cleanup();
        } catch (cleanupReason: unknown) {
          reason = new Error(
            `${errorMessage(reason)} Listener cleanup failed: ${errorMessage(cleanupReason)}`,
          );
        }
      }
      if (mountedRef.current && startRequestRef.current === requestId) {
        setError(
          `Could not start local wake-word listening: ${errorMessage(reason)}. Chat's push-to-talk button remains available.`,
        );
      }
    } finally {
      if (mountedRef.current && startRequestRef.current === requestId) setIsStarting(false);
    }
  }, [stop, detectionThreshold]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      const release = releaseRef.current;
      releaseRef.current = null;
      if (release) void release();
    };
  }, []);

  return {
    isListening,
    wakePhrase,
    isMonitoring,
    isSpeechDetected,
    isCapturingUtterance,
    isStarting,
    error,
    start,
    stop,
  };
}
