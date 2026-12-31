// Draws rows of the 3D stage off the main thread. Each worker runs its own
// instance of the core; the main thread sends the description from
// gh_stage_inputs and gets the pixels of its rows back.
const W = 960;
let core = null, state = 0, inputs = 0, band = 0, bandLen = 0;

async function start(msg) {
  const [wasm, ui, bandBytes] = await Promise.all(['./gh2.wasm', './data/ui.bin', './data/band.bin'].map(async (url) => {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`could not fetch ${url}`);
    return res.arrayBuffer();
  }));
  const { instance } = await WebAssembly.instantiate(wasm, {});
  core = instance.exports;
  if (core.__wasm_call_ctors) core.__wasm_call_ctors();
  const alloc = (n) => {
    const p = core.blood_alloc(n, 16) >>> 0;
    if (!p) throw new Error('stage worker out of memory');
    return p;
  };
  state = alloc(core.gh_size());
  core.gh_init(state);
  const at = alloc(ui.byteLength);
  new Uint8Array(core.memory.buffer, at, ui.byteLength).set(new Uint8Array(ui));
  if (!core.gh_load_ui(state, at, ui.byteLength)) throw new Error('invalid ui.bin');
  core.blood_free(at, ui.byteLength);
  bandLen = bandBytes.byteLength;
  band = alloc(bandLen);
  new Uint8Array(core.memory.buffer, band, bandLen).set(new Uint8Array(bandBytes));
  inputs = alloc(msg.words * 4);
  postMessage({ ready: true });
}

onmessage = async ({ data }) => {
  try {
    if (data.start) {
      await start(data);
      return;
    }
    const { y0, y1 } = data;
    const began = performance.now();
    new Uint32Array(core.memory.buffer, inputs, data.inputs.length).set(data.inputs);
    const ok = core.gh_stage_draw(state, inputs, data.inputs.length, band, bandLen, y0, y1) === 1;
    const pixels = new Uint8Array(core.memory.buffer, state + y0 * W * 4, (y1 - y0) * W * 4).slice();
    postMessage({ id: data.id, ok, y0, ms: performance.now() - began, pixels: pixels.buffer }, [pixels.buffer]);
  } catch (err) {
    postMessage({ error: String(err && err.message ? err.message : err) });
  }
};
