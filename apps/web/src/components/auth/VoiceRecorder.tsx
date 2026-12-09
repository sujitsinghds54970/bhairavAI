"use client";

import { useEffect, useRef, useState } from "react";
import { Mic, Square } from "lucide-react";

import { Button } from "@/components/ui/button";
import { convertRecordingToWav } from "@/lib/audio";

interface VoiceRecorderProps {
  audio: Blob | null;
  onAudioReady: (audio: Blob | null) => void;
  large?: boolean;
  buttonLabel?: string;
  disabled?: boolean;
}

export function VoiceRecorder({
  audio,
  onAudioReady,
  large = false,
  buttonLabel = "Record voice sample",
  disabled = false,
}: VoiceRecorderProps): React.JSX.Element {
  const [recording, setRecording] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
      if (recorderRef.current?.state === "recording") recorderRef.current.stop();
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  async function startRecording(): Promise<void> {
    setError(null);
    onAudioReady(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;
      recorder.ondataavailable = (event: BlobEvent) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onerror = () => {
        setError("Audio recording failed. Check microphone permissions and try again.");
        setRecording(false);
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
      };
      recorder.onstop = () => {
        setRecording(false);
        setProcessing(true);
        if (timeoutRef.current) clearTimeout(timeoutRef.current);
        timeoutRef.current = null;
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        void convertRecordingToWav(new Blob(chunksRef.current))
          .then(onAudioReady)
          .catch(() => setError("Could not decode the recording. Please record again."))
          .finally(() => setProcessing(false));
      };
      recorder.start();
      setRecording(true);
      timeoutRef.current = setTimeout(() => {
        if (recorder.state === "recording") recorder.stop();
      }, 20_000);
    } catch (reason: unknown) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Microphone access is unavailable in this browser.",
      );
    }
  }

  function stopRecording(): void {
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
    timeoutRef.current = null;
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
  }

  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant={recording ? "destructive" : "outline"}
        className={large ? "h-28 w-full flex-col rounded-2xl text-base" : undefined}
        onClick={recording ? stopRecording : () => void startRecording()}
        disabled={processing || disabled}
      >
        {recording ? <Square size={large ? 30 : 15} /> : <Mic size={large ? 36 : 15} />}
        {recording ? "Stop recording" : processing ? "Preparing audio…" : buttonLabel}
      </Button>
      <p className="text-xs text-muted-foreground">
        Speak clearly for at least 2 seconds. Audio is sent for processing and is not stored.
      </p>
      {audio && <p className="text-xs text-emerald-300">Voice sample ready.</p>}
      {error && <p role="alert" className="text-xs text-red-300">{error}</p>}
    </div>
  );
}
