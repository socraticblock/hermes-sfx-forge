// The silent output keeps this observation-only branch alive. No monitoring gain
// or destination connection in the game's audible graph is changed.
class SceneTap extends AudioWorkletProcessor {
  constructor({processorOptions: {lead, length}}) {
    super();
    this.start = null;
    this.lead = lead;
    this.length = length;
    this.stems = [new Int16Array(length), new Int16Array(length)];
    this.written = 0;
    this.peak = [0, 0];
  }
  process(inputs, outputs) {
    if (this.start === null) {
      // Arm against the first quantum that actually runs, not a main-thread estimate.
      this.start = currentFrame + this.lead;
      this.port.postMessage({start:this.start});
    }
    const from = Math.max(0, this.start - currentFrame);
    const to = Math.min(outputs[0][0].length, this.start + this.length - currentFrame);
    if (from >= to) return true;
    const offset = currentFrame + from - this.start;
    if (offset !== this.written) {
      this.port.postMessage({error:"Capture missed its start or a render block; retry."});
      return false;
    }
    for (let s = 0; s < 2; s++) {
      const channel = inputs[s][0]; // explicit mono speaker downmix
      for (let i = from; i < to; i++) {
        const v = channel ? channel[i] : 0;
        if (!(v >= -1 && v <= 1)) {
          this.port.postMessage({error:"Capture stem exceeded PCM headroom; lower the game bus gain and retry."});
          return false;
        }
        this.peak[s] = Math.max(this.peak[s], Math.abs(v));
        this.stems[s][offset + i - from] = Math.round(v * (v < 0 ? 32768 : 32767));
      }
    }
    this.written += to - from;
    if (this.written < this.length) return true;
    this.port.postMessage({stems:this.stems, peak:this.peak}, this.stems.map(s => s.buffer));
    return false;
  }
}
registerProcessor("studio-scene-tap-v1", SceneTap);
