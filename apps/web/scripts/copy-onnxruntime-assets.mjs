import { createRequire } from "node:module";
import { copyFile, mkdir, readdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const runtimeDirectory = dirname(require.resolve("onnxruntime-web"));
const publicDirectory = join(dirname(fileURLToPath(import.meta.url)), "../public/onnxruntime");
const runtimeFiles = (await readdir(runtimeDirectory)).filter(
  (file) =>
    file.startsWith("ort-wasm-simd-threaded.") &&
    (file.endsWith(".mjs") || file.endsWith(".wasm")),
);

for (const requiredFile of [
  "ort-wasm-simd-threaded.jsep.mjs",
  "ort-wasm-simd-threaded.jsep.wasm",
]) {
  if (!runtimeFiles.includes(requiredFile)) {
    throw new Error(`Required ONNX Runtime asset ${requiredFile} is missing from ${runtimeDirectory}`);
  }
}

await mkdir(publicDirectory, { recursive: true });
await Promise.all(
  runtimeFiles.map((file) => copyFile(join(runtimeDirectory, file), join(publicDirectory, file))),
);
