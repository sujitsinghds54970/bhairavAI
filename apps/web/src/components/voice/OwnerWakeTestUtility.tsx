"use client";

import { useEffect, useRef, useState } from "react";

interface RecordedSample {
  kind: "positive" | "negative";
  name: string;
  blob: Blob;
  durationSeconds: number;
  detected: boolean | null;
}

interface InferenceResult {
  kind: "positive" | "negative";
  name: string;
  detections: number;
  durationSeconds: number;
  detectedAtSeconds: number | null;
}

function pcm16ToWav(samples: Float32Array, sampleRate: number): Blob {
  const frameCount = samples.length;
  const buffer = new ArrayBuffer(44 + frameCount * 2);
  const view = new DataView(buffer);
  const writeText = (offset: number, text: string): void => {
    for (let index = 0; index < text.length; index += 1) {
      view.setUint8(offset + index, text.charCodeAt(index));
    }
  };
  writeText(0, "RIFF");
  view.setUint32(4, 36 + frameCount * 2, true);
  writeText(8, "WAVE");
  writeText(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeText(36, "data");
  view.setUint32(40, frameCount * 2, true);
  for (let index = 0; index < frameCount; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(44 + index * 2, value < 0 ? value * 32768 : value * 32767, true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

export function OwnerWakeTestUtility(): React.JSX.Element | null {
  const [permission, setPermission] = useState<PermissionState | "unavailable">("unavailable");
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [deviceId, setDeviceId] = useState("");
  const [engineStatus, setEngineStatus] = useState("Unavailable");
  const [modelLoaded, setModelLoaded] = useState(false);
  const [listening, setListening] = useState(false);
  const [recording, setRecording] = useState(false);
  const [sampleKind, setSampleKind] = useState<RecordedSample["kind"]>("positive");
  const [activity, setActivity] = useState(false);
  const [latestDetection, setLatestDetection] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [samples, setSamples] = useState<RecordedSample[]>([]);
  const [results, setResults] = useState<InferenceResult[]>([]);

  const streamRef = useRef<MediaStream | null>(null);
  const contextRef = useRef<AudioContext | null>(null);
  const workletRef = useRef<AudioWorkletNode | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const spotterRef = useRef<{
    processAudio: (samples: Float32Array, sampleRate: number) => Promise<Array<{ label: string; startTime: number }>>;
    dispose: () => void;
  } | null>(null);
  const pcmRef = useRef<Float32Array[]>([]);
  const recordingRef = useRef(false);
  const listeningRef = useRef(false);

  useEffect(() => {
    if (process.env.NODE_ENV === "production") return;
    void (async () => {
      try {
        if (!navigator.permissions?.query) {
          setPermission("unavailable");
        } else {
          const result = await navigator.permissions.query({ name: "microphone" as PermissionName });
          setPermission(result.state);
          result.onchange = () => setPermission(result.state);
        }
        const allDevices = await navigator.mediaDevices.enumerateDevices();
        setDevices(allDevices.filter((device) => device.kind === "audioinput"));
      } catch (reason: unknown) {
        setError(reason instanceof Error ? reason.message : "Could not inspect microphone devices.");
      }
    })();
    return () => stopCapture();
  }, []);

  if (process.env.NODE_ENV === "production") return null;

  async function loadSpotter(): Promise<{
    processAudio: (samples: Float32Array, sampleRate: number) => Promise<Array<{ label: string; startTime: number }>>;
    dispose: () => void;
  }> {
    setEngineStatus("Loading model");
    const [{ createKeywordSpotter }, dataResponse, metadataResponse] = await Promise.all([
      import("@sherpaw/kws"),
      fetch("/models/sherpa-kws-preload.data", { cache: "no-store" }),
      fetch("/models/sherpa-kws-preload.js.metadata", { cache: "no-store" }),
    ]);
    if (!dataResponse.ok || !metadataResponse.ok) {
      throw new Error("Sherpaw model assets could not be loaded.");
    }
    const metadata = await metadataResponse.json();
    const data = await dataResponse.arrayBuffer();
    const spotter = await createKeywordSpotter({
      model: { data, metadata },
      keywords: [{
        label: "HEY_BHAIRAV",
        matches: [{
          tokens: ["HH", "EY1", "B", "AA1", "R", "AH0", "V"],
          score: 1.5,
          threshold: 0.25,
        }],
      }],
      maxActivePaths: 4,
      signal: new AbortController().signal,
    });
    setModelLoaded(true);
    setEngineStatus("Loaded");
    return spotter;
  }

  async function stopCapture(): Promise<void> {
    listeningRef.current = false;
    recordingRef.current = false;
    setListening(false);
    setRecording(false);
    setActivity(false);
    if (workletRef.current) workletRef.current.port.onmessage = null;
    workletRef.current?.disconnect();
    sourceRef.current?.disconnect();
    workletRef.current = null;
    sourceRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    await contextRef.current?.close();
    contextRef.current = null;
    spotterRef.current?.dispose();
    spotterRef.current = null;
  }

  async function startCapture(mode: "live" | "record"): Promise<void> {
    setError(null);
    setLatestDetection(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error("Microphone access is unavailable in this browser.");
    }
    await stopCapture();
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: deviceId ? { exact: deviceId } : undefined,
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    streamRef.current = stream;
    setPermission("granted");
    const allDevices = await navigator.mediaDevices.enumerateDevices();
    setDevices(allDevices.filter((device) => device.kind === "audioinput"));

    const context = new AudioContext({ sampleRate: 16_000 });
    contextRef.current = context;
    await context.audioWorklet.addModule("/audio/pcm16-capture.js");
    await context.resume();

    const source = context.createMediaStreamSource(stream);
    const worklet = new AudioWorkletNode(context, "pcm16-capture");
    source.connect(worklet);
    worklet.connect(context.destination);

    sourceRef.current = source;
    workletRef.current = worklet;
    pcmRef.current = [];

    if (mode === "live") {
      spotterRef.current = await loadSpotter();
      listeningRef.current = true;
      setListening(true);
    } else {
      recordingRef.current = true;
      setRecording(true);
    }

    worklet.port.onmessage = (event: MessageEvent<Float32Array>) => {
      if (!(event.data instanceof Float32Array)) return;
      setActivity(true);
      const copy = event.data.slice();
      if (recordingRef.current) pcmRef.current.push(copy);
      if (!listeningRef.current || !spotterRef.current) return;
      void spotterRef.current.processAudio(copy, 16_000).then((detections) => {
        if (!listeningRef.current || detections.length === 0) return;
        const detection = detections[0];
        setLatestDetection(
          `${detection.label} at approximately ${detection.startTime.toFixed(2)} seconds`,
        );
      }).catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "Sherpaw inference failed.");
      });
    };
  }

  async function startLive(): Promise<void> {
    try {
      await startCapture("live");
      setEngineStatus("Listening");
    } catch (reason: unknown) {
      setEngineStatus("Error");
      setError(reason instanceof Error ? reason.message : "Could not start the live wake test.");
      await stopCapture();
    }
  }

  async function stopLive(): Promise<void> {
    await stopCapture();
    setEngineStatus("Stopped");
  }

  async function startRecording(): Promise<void> {
    try {
      await startCapture("record");
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not start recording.");
      await stopCapture();
    }
  }

  async function stopRecording(): Promise<void> {
    recordingRef.current = false;
    setRecording(false);
    const frameCount = pcmRef.current.reduce((count, frame) => count + frame.length, 0);
    const joined = new Float32Array(frameCount);
    let offset = 0;
    for (const frame of pcmRef.current) {
      joined.set(frame, offset);
      offset += frame.length;
    }
    const durationSeconds = frameCount / 16_000;
    const blob = pcm16ToWav(joined, 16_000);
    const name = `${sampleKind}-hey-bhairav-${Date.now()}.wav`;
    setSamples((current) => [...current, {
      kind: sampleKind,
      name,
      blob,
      durationSeconds,
      detected: null,
    }]);
    await stopCapture();
  }

  function exportSample(sample: RecordedSample): void {
    const url = URL.createObjectURL(sample.blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = sample.name;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  async function exportResults(): Promise<void> {
    const data = JSON.stringify({
      engine: "sherpa_onnx",
      modelVersion: "zipformer-zh-en-3M-2025-12-20",
      keyword: "HEY_BHAIRAV",
      tokens: ["HH", "EY1", "B", "AA1", "R", "AH0", "V"],
      threshold: 0.25,
      score: 1.5,
      results,
    }, null, 2);
    const url = URL.createObjectURL(new Blob([data], { type: "application/json" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `bhairav-wake-results-${Date.now()}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="mt-6 space-y-4 rounded-xl border border-amber-500/20 p-4">
      <h3 className="font-semibold">Owner Wake-Word Local Test</h3>
      <p className="text-sm text-muted-foreground">
        Development-only real Sherpaw inference. Audio stays in this browser and is not uploaded.
      </p>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-lg border p-3 text-sm">
          <div>Microphone permission: <strong>{permission}</strong></div>
          <div>Actual sample rate: <strong>{contextRef.current?.sampleRate ?? "not started"} Hz</strong></div>
          <div>Input activity: <strong>{activity ? "Active" : "Idle"}</strong></div>
          <label className="mt-2 block">
            <span className="block text-xs">Microphone</span>
            <select
              value={deviceId}
              onChange={(event) => setDeviceId(event.target.value)}
              className="mt-1 w-full rounded border px-2 py-1"
            >
              <option value="">Default microphone</option>
              {devices.map((device) => (
                <option key={device.deviceId} value={device.deviceId}>
                  {device.label || `Microphone ${device.deviceId.slice(0, 8)}`}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="rounded-lg border p-3 text-sm">
          <div>Engine: <strong>Sherpa-ONNX / Sherpaw</strong></div>
          <div>Model loaded: <strong>{modelLoaded ? "Yes" : "Not loaded"}</strong></div>
          <div>Status: <strong>{engineStatus}</strong></div>
          <div>Phrase: <strong>Hey Bhairav</strong></div>
          <div>Tokens: <strong>HH EY1 B AA1 R AH0 V</strong></div>
          <div>Latest detection: <strong>{latestDetection ?? "None"}</strong></div>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {!listening ? (
          <button type="button" onClick={() => void startLive()} className="rounded bg-amber-500 px-4 py-2 text-sm font-semibold text-black">
            START LIVE WAKE TEST
          </button>
        ) : (
          <button type="button" onClick={() => void stopLive()} className="rounded border px-4 py-2 text-sm">
            STOP LISTENING
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <select
          value={sampleKind}
          onChange={(event) => setSampleKind(event.target.value as RecordedSample["kind"])}
          className="rounded border px-2 py-1"
        >
          <option value="positive">Positive: Hey Bhairav</option>
          <option value="negative">Negative: other speech/noise</option>
        </select>
        {!recording ? (
          <button type="button" onClick={() => void startRecording()} className="rounded border px-3 py-1">
            Record 16 kHz WAV
          </button>
        ) : (
          <button type="button" onClick={() => void stopRecording()} className="rounded border px-3 py-1">
            Stop recording
          </button>
        )}
      </div>

      {samples.map((sample) => (
        <div key={sample.name} className="flex items-center justify-between rounded border p-2 text-sm">
          <span>{sample.kind} · {sample.durationSeconds.toFixed(1)} sec · 16 kHz mono WAV</span>
          <button type="button" onClick={() => exportSample(sample)} className="underline">
            Export
          </button>
        </div>
      ))}

      {error && <p role="alert" className="rounded border border-red-500/20 p-3 text-sm text-red-200">{error}</p>}
      {latestDetection && <p role="status" className="rounded border border-emerald-500/20 p-3 text-sm text-emerald-200">{latestDetection}</p>}
      {samples.length > 0 && (
        <button type="button" onClick={() => void exportResults()} className="rounded border px-3 py-1">
          Export results JSON
        </button>
      )}
    </section>
  );
}
