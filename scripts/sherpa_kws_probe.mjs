import { readFile } from "node:fs/promises";

import { createKeywordSpotter } from "../apps/web/node_modules/@sherpaw/kws/dist/node.js";

const modelDataPath =
  "/tmp/sherpa-preload.data";
const modelMetadataPath =
  "/tmp/sherpa-preload.js.metadata";

const data = await readFile(modelDataPath);
const metadata = JSON.parse(await readFile(modelMetadataPath, "utf8"));

const label = "HEY_BHAIRAV";
const thresholdArg = process.argv.find((arg) => arg.startsWith("--threshold="));
const threshold = Number(thresholdArg?.split("=")[1] ?? "0.25");
const pronunciations = [
  ["HH", "EY1", "B", "AA1", "R", "AH0", "V"],
];

const spotter = await createKeywordSpotter({
  model: {
    data: data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength),
    metadata,
  },
  keywords: [{
    label,
    matches: pronunciations.map((tokens) => ({
      tokens,
      score: 1.5,
      threshold,
    })),
  }],
  maxActivePaths: 4,
});

for (const pcmPath of process.argv.slice(2).filter((arg) => !arg.startsWith("--threshold="))) {
  const pcm = await readFile(pcmPath);
  const int16 = new Int16Array(
    pcm.buffer,
    pcm.byteOffset,
    Math.floor(pcm.byteLength / Int16Array.BYTES_PER_ELEMENT),
  );
  const float32 = new Float32Array(int16.length);
  for (let index = 0; index < int16.length; index += 1) {
    float32[index] = int16[index] / 32768;
  }
  const detections = await spotter.processAudio(float32, 16_000);
  console.log(JSON.stringify({ pcmPath, detections }));
  await spotter.reset();
}

spotter.dispose();
