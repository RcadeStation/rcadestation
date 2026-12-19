// Sound Test audio thread: runs StEngine (st-engine.js) on libgme (st.wasm) inside an AudioWorklet.
import { loadSt } from "./st-core.js";
import { StEngine } from "./st-engine.js";

class SoundTest extends AudioWorkletProcessor {
  constructor(opts) {
    super();
    this.e = null;
    const queue = [];
    this.port.onmessage = (ev) => (this.e ? this.e.handle(ev.data) : queue.push(ev.data));
    loadSt(opts.processorOptions.wasm).then((st) => {
      this.e = new StEngine(st, sampleRate, (m, t) => this.port.postMessage(m, t || []));
      this.port.postMessage({ ev: "ready" });
      for (const m of queue.splice(0)) this.e.handle(m);
    }, (err) => this.port.postMessage({ ev: "error", message: String(err) }));
  }

  process(_inputs, outputs) {
    const out = outputs[0];
    if (this.e) this.e.render(out[0], out[1] || out[0]);
    return true;
  }
}

registerProcessor("rcade-soundtest", SoundTest);
