class Pcm16CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frame = new Float32Array(512);
    this.frameOffset = 0;
  }

  process(inputs, outputs) {
    const input = inputs[0];
    const output = outputs[0];
    if (input?.[0]) {
      const samples = input[0];
      let offset = 0;
      while (offset < samples.length) {
        const count = Math.min(512 - this.frameOffset, samples.length - offset);
        this.frame.set(samples.subarray(offset, offset + count), this.frameOffset);
        offset += count;
        this.frameOffset += count;
        if (this.frameOffset === 512) {
          this.port.postMessage(this.frame);
          this.frame = new Float32Array(512);
          this.frameOffset = 0;
        }
      }
    }
    if (output?.[0]) {
      output[0].fill(0);
    }
    return true;
  }
}

registerProcessor("pcm16-capture", Pcm16CaptureProcessor);
