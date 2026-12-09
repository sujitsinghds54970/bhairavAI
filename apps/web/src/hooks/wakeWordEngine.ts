export type WakeWordEngineId =
  | "porcupine"
  | "sherpa_onnx"
  | "micro_wake_word"
  | "tfjs_experimental";

export interface WakeWordConfig {
  enabled: boolean;
  engine: WakeWordEngineId;
  phrase: string | null;
  modelFile: string | null;
  modelFormat: string;
  modelVersion: string | null;
  modelChecksum: string | null;
  licenseReference: string;
  status: string;
}

export type WakeWordStatus =
  | "unavailable"
  | "disabled"
  | "starting"
  | "listening"
  | "detected"
  | "stopped"
  | "error";

export interface WakeWordEngine {
  initialize(config: WakeWordConfig): Promise<void>;
  start(onDetection: () => void): Promise<void>;
  stop(): Promise<void>;
  destroy(): Promise<void>;
  getStatus(): WakeWordStatus;
}
