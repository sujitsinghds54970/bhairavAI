"use client";

import { useCallback, useRef, useState } from "react";

export type VoiceAssistantStatus =
  | "idle"
  | "connecting"
  | "listening"
  | "processing"
  | "speaking";

interface VoiceAssistantHandlers {
  utterancePcm16?: Int16Array;
  voiceAccessPermit?: string;
  onComplete?: () => void;
  onError?: (message: string) => void;
}

function resampleToPcm16(samples: Float32Array, sourceRate: number): ArrayBuffer {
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
  return pcm.buffer;
}

function decodeBase64(value: string): Uint8Array<ArrayBuffer> {
  const binary = window.atob(value);
  const bytes = new Uint8Array(new ArrayBuffer(binary.length));
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return bytes;
}

export function useVoiceAssistant(): {
  status: VoiceAssistantStatus;
  analyser: AnalyserNode | null;
  audioElement: HTMLAudioElement | null;
  error: string | null;
  start: (tenantId: string, handlers?: VoiceAssistantHandlers) => Promise<void>;
  stop: () => void;
} {
  const [status, setStatus] = useState<VoiceAssistantStatus>("idle");
  const [analyser, setAnalyser] = useState<AnalyserNode | null>(null);
  const [audioElement, setAudioElement] = useState<HTMLAudioElement | null>(null);
  const [error, setError] = useState<string | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const contextRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const workletRef = useRef<AudioWorkletNode | null>(null);
  const muteRef = useRef<GainNode | null>(null);
  const playbackTimeRef = useRef(0);
  const playbackSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());
  const chunksRef = useRef<Uint8Array<ArrayBuffer>[]>([]);
  const pendingPcmRef = useRef(new Int16Array(0));
  const runIdRef = useRef(0);
  const handlersRef = useRef<VoiceAssistantHandlers>({});
  const completedRef = useRef(false);
  const acceptsAudioRef = useRef(false);

  const cleanup = useCallback((closeSocket: boolean): void => {
    acceptsAudioRef.current = false;
    const socket = socketRef.current;
    if (closeSocket && socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: "stop" }));
    }
    if (closeSocket && socket && socket.readyState <= WebSocket.OPEN) {
      socket.close(1000, "Voice turn complete");
    }
    socketRef.current = null;
    workletRef.current?.disconnect();
    sourceRef.current?.disconnect();
    muteRef.current?.disconnect();
    workletRef.current = null;
    sourceRef.current = null;
    muteRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    for (const source of playbackSourcesRef.current) {
      try {
        source.stop();
      } catch {
        // A completed audio source cannot be stopped again.
      }
    }
    playbackSourcesRef.current.clear();
  }, []);

  const stop = useCallback((): void => {
    runIdRef.current += 1;
    cleanup(true);
    void contextRef.current?.close();
    contextRef.current = null;
    setAnalyser(null);
    setAudioElement(null);
    setStatus("idle");
    setError(null);
  }, [cleanup]);

  const start = useCallback(
    async (tenantId: string, handlers: VoiceAssistantHandlers = {}): Promise<void> => {
      if (!tenantId) throw new Error("Select a tenant before starting voice assistance.");
      if (!handlers.utterancePcm16 && !navigator.mediaDevices?.getUserMedia) {
        throw new Error("Microphone access is not available in this browser.");
      }
      stop();
      const runId = ++runIdRef.current;
      handlersRef.current = handlers;
      completedRef.current = false;
      chunksRef.current = [];
      pendingPcmRef.current = new Int16Array(0);
      setError(null);
      setStatus("connecting");

      try {
        const stream = handlers.utterancePcm16
          ? null
          : await navigator.mediaDevices.getUserMedia({
              audio: {
                channelCount: 1,
                echoCancellation: true,
                noiseSuppression: true,
                autoGainControl: true,
              },
            });
        if (runIdRef.current !== runId) {
          stream?.getTracks().forEach((track) => track.stop());
          return;
        }
        streamRef.current = stream;
        const context = new AudioContext({ sampleRate: 16_000 });
        contextRef.current = context;
        if (stream) await context.audioWorklet.addModule("/audio/pcm16-capture.js");
        if (runIdRef.current !== runId) return;
        await context.resume();
        if (runIdRef.current !== runId) return;

        const url = new URL("/api/v1/voice/ws/voice-assistant", window.location.origin);
        if (["localhost", "127.0.0.1"].includes(window.location.hostname)) {
          url.port = "8000";
        }
        url.protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
        url.searchParams.set("tenant_id", tenantId);
        if (handlers.voiceAccessPermit) {
          url.searchParams.set("voice_access_permit", handlers.voiceAccessPermit);
        }
        const socket = new WebSocket(url);
        socket.binaryType = "arraybuffer";
        socketRef.current = socket;

        await new Promise<void>((resolve, reject) => {
          const timeout = window.setTimeout(
            () => reject(new Error("Voice assistant connection timed out.")),
            15_000,
          );
          socket.onmessage = (event: MessageEvent<string>) => {
            try {
              const payload: unknown = JSON.parse(event.data);
              if (typeof payload !== "object" || payload === null || !("type" in payload)) {
                throw new Error("Voice service returned an invalid response.");
              }
              const message = payload as Record<string, unknown>;
              if (message.type === "voice.connected") {
                window.clearTimeout(timeout);
                resolve();
              } else if (message.type === "error") {
                window.clearTimeout(timeout);
                reject(
                  new Error(
                    typeof message.message === "string"
                      ? message.message
                      : "Voice assistant connection failed.",
                  ),
                );
              }
            } catch (reason: unknown) {
              window.clearTimeout(timeout);
              reject(
                reason instanceof Error ? reason : new Error("Invalid voice service response."),
              );
            }
          };
          socket.onerror = () => {
            window.clearTimeout(timeout);
            reject(new Error("Voice WebSocket connection failed."));
          };
          socket.onclose = (event) => {
            window.clearTimeout(timeout);
            if (!completedRef.current) {
              reject(new Error(event.reason || "Voice connection closed during setup."));
            }
          };
        });
        if (runIdRef.current !== runId) return;

        const analyserNode = context.createAnalyser();
        analyserNode.fftSize = 128;
        analyserNode.connect(context.destination);
        setAnalyser(analyserNode);
        playbackTimeRef.current = context.currentTime;

        socket.onmessage = (event: MessageEvent<string>) => {
          let message: Record<string, unknown>;
          try {
            const parsed: unknown = JSON.parse(event.data);
            if (typeof parsed !== "object" || parsed === null) return;
            message = parsed as Record<string, unknown>;
          } catch {
            return;
          }
          if (message.type === "status") {
            if (message.state === "processing") {
              acceptsAudioRef.current = false;
              setStatus("processing");
            } else if (message.state === "listening") {
              if (!completedRef.current) {
                acceptsAudioRef.current = true;
                setStatus("listening");
              }
            } else if (message.state === "speaking") {
              acceptsAudioRef.current = false;
              setStatus("speaking");
            }
            return;
          }
          if (message.type === "transcript") {
            window.dispatchEvent(
              new CustomEvent("bhairav-voice-transcript", {
                detail: typeof message.text === "string" ? message.text : "",
              }),
            );
            return;
          }
          if (message.type === "approval_required") {
            window.dispatchEvent(
              new CustomEvent("bhairav-voice-approval-required", {
                detail: typeof message.message === "string" ? message.message : "",
              }),
            );
            return;
          }
          if (message.type === "notice") {
            window.dispatchEvent(
              new CustomEvent("bhairav-voice-notice", {
                detail: typeof message.message === "string" ? message.message : "",
              }),
            );
            return;
          }
          if (message.type === "audio.chunk" && typeof message.audio === "string") {
            chunksRef.current.push(decodeBase64(message.audio));
            const chunk = chunksRef.current[chunksRef.current.length - 1];
            const audioBuffer = context.createBuffer(1, chunk.length / 2, 24_000);
            const samples = audioBuffer.getChannelData(0);
            const view = new DataView(chunk.buffer, chunk.byteOffset, chunk.byteLength);
            for (let index = 0; index < samples.length; index += 1) {
              samples[index] = view.getInt16(index * 2, true) / 32768;
            }
            const source = context.createBufferSource();
            source.buffer = audioBuffer;
            source.connect(analyserNode);
            source.start(Math.max(context.currentTime, playbackTimeRef.current));
            playbackTimeRef.current = Math.max(context.currentTime, playbackTimeRef.current) +
              audioBuffer.duration;
            playbackSourcesRef.current.add(source);
            source.onended = () => playbackSourcesRef.current.delete(source);
            return;
          }
          if (message.type === "audio.complete") {
            completedRef.current = true;
            acceptsAudioRef.current = false;
            const waitForPlayback = Math.max(0, playbackTimeRef.current - context.currentTime);
            window.setTimeout(() => {
              cleanup(true);
              void context.close();
              contextRef.current = null;
              setAnalyser(null);
              setAudioElement(null);
              setStatus("idle");
              handlersRef.current.onComplete?.();
            }, waitForPlayback * 1000 + 100);
            return;
          }
          if (message.type === "error") {
            const detail =
              typeof message.message === "string" ? message.message : "Voice processing failed.";
            setError(detail);
            handlersRef.current.onError?.(detail);
            stop();
          }
        };
        socket.onclose = () => {
          if (!completedRef.current && socketRef.current === socket) {
            setError("Voice connection closed before the response completed.");
            cleanup(false);
            setStatus("idle");
            handlersRef.current.onError?.("Voice connection closed before the response completed.");
          }
        };

        if (stream) {
          const source = context.createMediaStreamSource(stream);
          const worklet = new AudioWorkletNode(context, "pcm16-capture");
          const mute = context.createGain();
          mute.gain.value = 0;
          source.connect(worklet);
          worklet.connect(mute);
          mute.connect(context.destination);
          worklet.port.onmessage = (event: MessageEvent<Float32Array>) => {
            if (
              !acceptsAudioRef.current ||
              socket.readyState !== WebSocket.OPEN ||
              !(event.data instanceof Float32Array)
            ) {
              return;
            }
            const resampled = new Int16Array(
              resampleToPcm16(event.data, context.sampleRate),
            );
            const pending = pendingPcmRef.current;
            const combined = new Int16Array(pending.length + resampled.length);
            combined.set(pending);
            combined.set(resampled, pending.length);
            let offset = 0;
            while (combined.length - offset >= 512) {
              socket.send(combined.slice(offset, offset + 512).buffer);
              offset += 512;
            }
            pendingPcmRef.current = combined.slice(offset);
          };
          sourceRef.current = source;
          workletRef.current = worklet;
          muteRef.current = mute;
          acceptsAudioRef.current = true;
          setStatus("listening");
        } else if (handlers.utterancePcm16) {
          const samples = handlers.utterancePcm16;
          let offset = 0;
          while (offset < samples.length) {
            const frame = new Int16Array(512);
            const count = Math.min(512, samples.length - offset);
            frame.set(samples.subarray(offset, offset + count));
            socket.send(frame.buffer);
            offset += count;
          }
          socket.send(JSON.stringify({ type: "utterance.complete" }));
          setStatus("processing");
        }
      } catch (reason: unknown) {
        if (runIdRef.current !== runId) return;
        cleanup(true);
        void contextRef.current?.close();
        contextRef.current = null;
        const detail =
          reason instanceof Error ? reason.message : "Voice assistant could not start.";
        setError(detail);
        setStatus("idle");
        throw new Error(detail);
      }
    },
    [cleanup, stop],
  );

  return { status, analyser, audioElement, error, start, stop };
}
