declare module "openwakeword-wasm-browser" {
  export interface WakeWordEngineOptions {
    baseAssetUrl?: string;
    ortWasmPath?: string;
    keywords?: string[];
    modelFiles?: Record<string, string>;
    detectionThreshold?: number;
    cooldownMs?: number;
  }

  export interface WakeWordDetection {
    keyword: string;
    score: number;
    at: number;
  }

  export default class WakeWordEngine {
    constructor(options?: WakeWordEngineOptions);
    load(): Promise<void>;
    start(options?: { deviceId?: string; gain?: number }): Promise<void>;
    stop(): Promise<void>;
    on(event: "detect", handler: (detection: WakeWordDetection) => void): () => void;
    on(event: "error", handler: (error: unknown) => void): () => void;
    on(event: "speech-start" | "speech-end", handler: () => void): () => void;
  }
}
