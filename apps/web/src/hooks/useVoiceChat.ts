"use client";

import { useCallback, useRef, useState } from "react";

export type VoiceChatStatus = "idle" | "connecting" | "listening" | "speaking";
export type VoiceTranscript = { role: "user" | "assistant"; text: string };

const REALTIME_SAMPLE_RATE = 24_000;

function encodeBase64(bytes: Uint8Array): string {
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return window.btoa(binary);
}

function resampleAndEncode(samples: Float32Array, sourceRate: number): string {
  const ratio = sourceRate / REALTIME_SAMPLE_RATE;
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
  return encodeBase64(new Uint8Array(pcm.buffer));
}

export function useVoiceChat(): {
  status: VoiceChatStatus;
  transcripts: VoiceTranscript[];
  liveTranscript: VoiceTranscript | null;
  error: string | null;
  start: (tenantId: string) => Promise<void>;
  stop: () => void;
} {
  const [status, setStatus] = useState<VoiceChatStatus>("idle");
  const [transcripts, setTranscripts] = useState<VoiceTranscript[]>([]);
  const [liveTranscript, setLiveTranscript] = useState<VoiceTranscript | null>(null);
  const [error, setError] = useState<string | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const contextRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const gainRef = useRef<GainNode | null>(null);
  const playbackSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());
  const playbackTimeRef = useRef(0);
  const speakingRef = useRef(false);
  const responseAudioCompleteRef = useRef(false);
  const speechFramesRef = useRef(0);
  const liveTranscriptRef = useRef<VoiceTranscript | null>(null);
  const assistantTranscriptEventRef = useRef<"output_text" | "audio_transcript" | null>(null);

  const updateLiveTranscript = useCallback((role: VoiceTranscript["role"], text: string) => {
    const current = liveTranscriptRef.current;
    const next = {
      role,
      text: current?.role === role ? current.text + text : text,
    };
    liveTranscriptRef.current = next;
    setLiveTranscript(next);
  }, []);

  const finishLiveTranscript = useCallback(() => {
    const current = liveTranscriptRef.current;
    if (current?.text.trim()) {
      setTranscripts((items) => [...items, { ...current, text: current.text.trim() }]);
    }
    liveTranscriptRef.current = null;
    setLiveTranscript(null);
  }, []);

  const commitLiveTranscript = useCallback(
    (role: VoiceTranscript["role"], text: string) => {
      liveTranscriptRef.current = null;
      setLiveTranscript(null);
      if (text.trim()) setTranscripts((items) => [...items, { role, text: text.trim() }]);
    },
    [],
  );

  const stop = useCallback(() => {
    const socket = socketRef.current;
    socketRef.current = null;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.close(1000, "Voice session ended");
    }
    processorRef.current?.disconnect();
    sourceRef.current?.disconnect();
    gainRef.current?.disconnect();
    processorRef.current = null;
    sourceRef.current = null;
    gainRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    for (const source of playbackSourcesRef.current) {
      source.stop();
    }
    playbackSourcesRef.current.clear();
    playbackTimeRef.current = 0;
    responseAudioCompleteRef.current = false;
    void contextRef.current?.close();
    contextRef.current = null;
    speakingRef.current = false;
    setStatus("idle");
  }, []);

  const start = useCallback(async (tenantId: string) => {
    if (!tenantId) throw new Error("Select a tenant before starting voice conversation.");
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error("Microphone access is not available in this browser.");
    }
    stop();
    setError(null);
    setTranscripts([]);
    setLiveTranscript(null);
    liveTranscriptRef.current = null;
    assistantTranscriptEventRef.current = null;
    responseAudioCompleteRef.current = false;
    setStatus("connecting");

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;
      const context = new AudioContext({ sampleRate: REALTIME_SAMPLE_RATE });
      contextRef.current = context;
      playbackTimeRef.current = context.currentTime;
      await context.resume();

      const url = new URL("/api/v1/voice/stream", window.location.origin);
      if (["localhost", "127.0.0.1"].includes(window.location.hostname)) {
        url.port = "8000";
      }
      url.protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      url.searchParams.set("tenant_id", tenantId);
      const socket = new WebSocket(url);
      socketRef.current = socket;

      await new Promise<void>((resolve, reject) => {
        const timeout = window.setTimeout(
          () => reject(new Error("Realtime voice connection timed out.")),
          15_000,
        );
        socket.onmessage = (message: MessageEvent<string>) => {
          let event: Record<string, unknown>;
          try {
            const parsed: unknown = JSON.parse(message.data);
            if (typeof parsed !== "object" || parsed === null) {
              throw new Error("The voice service sent an invalid connection response.");
            }
            event = parsed as Record<string, unknown>;
          } catch (reason: unknown) {
            window.clearTimeout(timeout);
            reject(
              reason instanceof Error
                ? reason
                : new Error("The voice service sent an invalid connection response."),
            );
            return;
          }
          if (event.type === "voice.connected") {
            window.clearTimeout(timeout);
            resolve();
          } else if (event.type === "error") {
            const providerError =
              typeof event.error === "object" && event.error !== null
                ? (event.error as Record<string, unknown>).message
                : null;
            window.clearTimeout(timeout);
            reject(
              new Error(
                typeof event.message === "string"
                  ? event.message
                  : typeof providerError === "string"
                    ? providerError
                    : "Realtime voice session configuration failed.",
              ),
            );
          }
        };
        socket.onopen = () => undefined;
        socket.onerror = () => {
          window.clearTimeout(timeout);
          reject(
            new Error(
              "Voice WebSocket handshake failed. Check that the API is running on port 8000 and sign in again.",
            ),
          );
        };
        socket.onclose = (event) => {
          window.clearTimeout(timeout);
          reject(
            new Error(event.reason || `Voice connection closed before setup (code ${event.code}).`),
          );
        };
      });

      socket.onmessage = (message: MessageEvent<string>) => {
        let event: Record<string, unknown>;
        try {
          const parsed: unknown = JSON.parse(message.data);
          if (typeof parsed !== "object" || parsed === null) return;
          event = parsed as Record<string, unknown>;
        } catch {
          setError("The voice service sent an invalid event.");
          return;
        }

        if (event.type === "voice.connected" || event.type === "session.updated") {
          setStatus("listening");
        } else if (event.type === "error") {
          const providerError =
            typeof event.error === "object" && event.error !== null
              ? (event.error as Record<string, unknown>).message
              : null;
          setError(
            typeof event.message === "string"
              ? event.message
              : typeof providerError === "string"
                ? providerError
                : "Realtime voice failed.",
          );
        } else if (event.type === "notice" && typeof event.message === "string") {
          setError(event.message);
        } else if (event.type === "response.created") {
          responseAudioCompleteRef.current = false;
          for (const playback of playbackSourcesRef.current) playback.stop();
          playbackSourcesRef.current.clear();
          playbackTimeRef.current = context.currentTime;
          speakingRef.current = true;
          setStatus("speaking");
        } else if (event.type === "input_audio_buffer.speech_started") {
          finishLiveTranscript();
          assistantTranscriptEventRef.current = null;
          setStatus("listening");
        } else if (
          (event.type === "input_audio_transcription.delta" ||
            event.type === "conversation.item.input_audio_transcription.delta") &&
          typeof event.delta === "string"
        ) {
          updateLiveTranscript("user", event.delta);
        } else if (
          (event.type === "input_audio_transcription.completed" ||
            event.type === "conversation.item.input_audio_transcription.completed") &&
          typeof event.transcript === "string"
        ) {
          commitLiveTranscript("user", event.transcript);
        } else if (
          (event.type === "response.output_audio_transcript.delta" ||
            event.type === "response.output_text.delta") &&
          typeof event.delta === "string"
        ) {
          const transcriptEvent =
            event.type === "response.output_text.delta" ? "output_text" : "audio_transcript";
          if (
            assistantTranscriptEventRef.current === null ||
            assistantTranscriptEventRef.current === transcriptEvent
          ) {
            assistantTranscriptEventRef.current = transcriptEvent;
            updateLiveTranscript("assistant", event.delta);
          }
        } else if (
          (event.type === "response.output_audio_transcript.done" ||
            event.type === "response.output_text.done") &&
          (typeof event.transcript === "string" || typeof event.text === "string")
        ) {
          const transcriptEvent =
            event.type === "response.output_text.done" ? "output_text" : "audio_transcript";
          if (
            assistantTranscriptEventRef.current === null ||
            assistantTranscriptEventRef.current === transcriptEvent
          ) {
            const transcript =
              typeof event.transcript === "string" ? event.transcript : event.text;
            if (typeof transcript === "string") {
              commitLiveTranscript("assistant", transcript);
            }
          }
        } else if (
          event.type === "response.output_audio.delta" &&
          typeof event.delta === "string"
        ) {
          const bytes = Uint8Array.from(window.atob(event.delta), (character) =>
            character.charCodeAt(0),
          );
          const pcm = new Int16Array(bytes.buffer, bytes.byteOffset, Math.floor(bytes.length / 2));
          const audio = context.createBuffer(1, pcm.length, REALTIME_SAMPLE_RATE);
          const channel = audio.getChannelData(0);
          for (let index = 0; index < pcm.length; index += 1) {
            channel[index] = (pcm[index] ?? 0) / 32768;
          }
          const source = context.createBufferSource();
          source.buffer = audio;
          source.connect(context.destination);
          source.onended = () => {
            playbackSourcesRef.current.delete(source);
            if (playbackSourcesRef.current.size === 0 && responseAudioCompleteRef.current) {
              speakingRef.current = false;
              if (socketRef.current === socket) setStatus("listening");
            }
          };
          playbackSourcesRef.current.add(source);
          const startAt = Math.max(context.currentTime + 0.02, playbackTimeRef.current);
          source.start(startAt);
          playbackTimeRef.current = startAt + audio.duration;
          speakingRef.current = true;
          setStatus("speaking");
        } else if (event.type === "response.done") {
          assistantTranscriptEventRef.current = null;
          responseAudioCompleteRef.current = true;
          if (playbackSourcesRef.current.size === 0) {
            speakingRef.current = false;
            if (socketRef.current === socket) setStatus("listening");
          }
        }
      };

      socket.onclose = () => {
        if (socketRef.current === socket) stop();
      };
      socket.onerror = () => {
        if (socketRef.current === socket) {
          setError("The realtime voice connection encountered an error.");
          stop();
        }
      };

      const source = context.createMediaStreamSource(stream);
      const processor = context.createScriptProcessor(2048, 1, 1);
      const silentGain = context.createGain();
      silentGain.gain.value = 0;
      processor.onaudioprocess = (audioEvent) => {
        const samples = audioEvent.inputBuffer.getChannelData(0);
        let energy = 0;
        for (const sample of samples) energy += sample * sample;
        const rms = Math.sqrt(energy / samples.length);
        if (speakingRef.current && rms > 0.035) {
          speechFramesRef.current += 1;
          if (speechFramesRef.current >= 2 && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: "response.cancel" }));
            for (const playback of playbackSourcesRef.current) playback.stop();
            playbackSourcesRef.current.clear();
            playbackTimeRef.current = context.currentTime;
            responseAudioCompleteRef.current = true;
            speakingRef.current = false;
            setStatus("listening");
          }
        } else {
          speechFramesRef.current = 0;
        }
        if (socket.readyState === WebSocket.OPEN) {
          socket.send(
            JSON.stringify({
              type: "input_audio_buffer.append",
              audio: resampleAndEncode(samples, context.sampleRate),
            }),
          );
        }
      };
      source.connect(processor);
      processor.connect(silentGain);
      silentGain.connect(context.destination);
      sourceRef.current = source;
      processorRef.current = processor;
      gainRef.current = silentGain;
      setStatus("listening");
    } catch (reason: unknown) {
      stop();
      const message = reason instanceof Error ? reason.message : "Could not start voice chat.";
      setError(message);
      throw new Error(message, { cause: reason });
    }
  }, [commitLiveTranscript, finishLiveTranscript, stop, updateLiveTranscript]);

  return { status, transcripts, liveTranscript, error, start, stop };
}
