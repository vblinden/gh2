// Frame time of the web build without a browser: runs gh2.wasm in Node.
// Usage: node tools/web_perf.mjs [--wasm file] [--from ms] [--ms n] [--multi vs|fo|coop] song...
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const port = fileURLToPath(new URL('../port/', import.meta.url));
let wasm = port + 'web/gh2.wasm', from = 12000, span = 8000, multi = -1;
const songs = [];
const args = process.argv.slice(2);
while (args.length) {
  const a = args.shift();
  if (a === '--wasm') wasm = args.shift();
  else if (a === '--from') from = Number(args.shift());
  else if (a === '--ms') span = Number(args.shift());
  else if (a === '--multi') { multi = ['vs', 'fo', 'coop'].indexOf(args.shift()); if (multi < 0) throw new Error('--multi vs|fo|coop'); }
  else songs.push(Number(a));
}
const { instance } = await WebAssembly.instantiate(readFileSync(wasm), {});
const e = instance.exports;
if (e.__wasm_call_ctors) e.__wasm_call_ctors();
const put = (...files) => {
  const file = files[0], b = Buffer.concat(files.map((f) => readFileSync(port + 'assets/' + f)));
  const p = e.blood_alloc(b.length, 16) >>> 0;
  if (!p) throw new Error('out of memory for ' + file);
  new Uint8Array(e.memory.buffer, p, b.length).set(b);
  return [p, b.length];
};
const g = e.blood_alloc(e.gh_size(), 16) >>> 0;
const [ui, uiLen] = put('ui.bin');
const [charts, chartsLen] = put('charts.bin', ...(multi >= 0 ? ['multi_charts.bin'] : []));
const [band, bandLen] = put('band.bin');
function report(name, cost) {
  cost.sort((a, b) => a - b);
  const avg = cost.reduce((a, b) => a + b, 0) / cost.length;
  console.log(`${name}: avg ${avg.toFixed(2)} ms, 95% ${cost[Math.floor(cost.length * 0.95)].toFixed(2)}, worst ${cost.at(-1).toFixed(2)}`);
}
for (const song of songs.length ? songs : [0, 5, 10, 15, 20, 25, 30, 35]) {
  e.gh_init(g);
  if (!e.gh_load_ui(g, ui, uiLen)) throw new Error('invalid ui.bin');
  if (!(multi >= 0 ? e.gh_debug_start_multi(g, charts, chartsLen, song, 3, multi) : e.gh_debug_start_song(g, charts, chartsLen, song, 3))) throw new Error('cannot start song ' + song);
  // Chart entry: offset, count; notes are 16 bytes (start, end, fret).
  let view = new DataView(e.memory.buffer);
  const u32 = (at) => view.getUint32(at, true);
  const entry = charts + 16 + (song * 4 + 3) * 12;
  const notes = charts + 16 + u32(charts + 12) * 12 + u32(entry);
  const count = u32(entry + 4);
  let next = 0, held = 0, holdEnd = 0;
  const cost = [];
  for (let t = 0; t < from + span; t += 16) {
    e.gh_debug_set_draw(g, t >= from - 400 ? 1 : 0);
    const t0 = performance.now();
    let input = 0;
    if (view.buffer !== e.memory.buffer) view = new DataView(e.memory.buffer);
    if (t > 64 && next < count && u32(notes + next * 16) <= t) {
      const start = u32(notes + next * 16);
      held = 0; holdEnd = start + 60;
      for (; next < count && u32(notes + next * 16) === start; next++) {
        held |= 1 << view.getUint8(notes + next * 16 + 8);
        holdEnd = Math.max(holdEnd, u32(notes + next * 16 + 4));
      }
      input = 1 << 13 | 1 << 5;
    }
    if (t > holdEnd) held = 0;
    let info;
    try {
      e.gh_load_band(g, band, bandLen);
      info = multi >= 0
        ? e.gh_tick_multi(g, charts, chartsLen, t, 16, t > 64 ? e.gh_debug_autoplay(g, 0, t) : 0, t > 64 ? e.gh_debug_autoplay(g, 1, t) : 0, -1, -1)
        : e.gh_tick(g, charts, chartsLen, t, 16, input | held, -1, -1);
    } catch (err) {
      const at = e.__blood_last_trap_ptr() >>> 0;
      const text = Buffer.from(e.memory.buffer, at, 512).toString('latin1').replace(/[^\x20-\x7e]+/g, ' ');
      throw new Error(`song ${song} trapped at ${t} ms, ${e.memory.buffer.byteLength >> 20} MiB: ${text}`);
    }
    if ((info & 255) === 5) e.gh_audio_ready(g, 300000);
    if (t >= from && (info & 255) !== 2) throw new Error(`song ${song} left play at ${t} ms (phase ${info & 255})`);
    if (t >= from) cost.push(performance.now() - t0);
  }
  report(`song ${song} one thread`, cost);
  // What the browser does: workers draw the stage, the main thread the rest.
  const inputs = e.blood_alloc(21 * 4, 16) >>> 0;
  // Row shares move towards equal time as in main.js balanceStage.
  let edges = [0, 150, 280, 540];
  const main = [], slowest = [];
  for (let t = from + span; t < from + span + 1500; t += 16) {
    e.gh_stage_supplied(g);
    let t0 = performance.now();
    e.gh_tick(g, charts, chartsLen, t, 16, 0, -1, -1);
    main.push(performance.now() - t0);
    if (!e.gh_stage_inputs(g, inputs, 21)) break;
    const ms = [0, 1, 2].map((i) => {
      t0 = performance.now();
      e.gh_stage_draw(g, inputs, 21, band, bandLen, edges[i], edges[i + 1]);
      return performance.now() - t0;
    });
    slowest.push(Math.max(...ms));
    const share = (ms[0] + ms[1] + ms[2]) / 3;
    const next = edges.slice();
    for (let k = 1, w = 0, before = 0; k < 3; k++) {
      while (w < 2 && before + ms[w] < share * k) before += ms[w++];
      const ideal = edges[w] + (edges[w + 1] - edges[w]) * Math.min(1, (share * k - before) / Math.max(ms[w], 0.01));
      next[k] = Math.round(edges[k] + (ideal - edges[k]) * 0.3);
      next[k] = Math.max(next[k - 1] + 24, Math.min(540 - 24 * (3 - k), next[k]));
    }
    edges = next;
  }
  report('  main thread', main);
  report('  slowest of 3 workers', slowest);
}
