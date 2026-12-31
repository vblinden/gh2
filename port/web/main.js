// Browser host for the Guitar Hero II Blood port.
// The game logic/renderer lives in Blood (gh2.wasm). This file provides the canvas,
// keyboard/mouse input, WebAudio playback of the extracted band/guitar stems and the
// HTMLAudio preview loop.

import { TUT_VO_IDS } from './tutorial_vo_ids.js';
import { whammyCorrectionFactor } from './audio_math.js';

const W = 960, H = 540;
// Tutorial backing songs (gh_stat 143 slot -> stem id): the 9
// tutorialXXX songs appended to charts.bin at virtual indices 64..72
// by tools/build_tutorial_data.py (tutorial_meta.TUT_BACKING_IDS).
const TUT_BACKINGS = ['tutorial102', 'tutorial103', 'tutorial104', 'tutorial105',
  'tutorial202', 'tutorial203', 'tutorial204', 'tutorial205', 'tutorial206'];
const $ = id => document.getElementById(id);
const canvas = $('game');
const ctx = canvas.getContext('2d', { alpha: false });
const statusEl = $('status');

const IN = {
  fretHeld: i => 1 << i,
  strumHeld: 1 << 5,
  fretEdge: i => 1 << (8 + i),
  strumEdge: 1 << 13,
  enter: 1 << 14,
  esc: 1 << 15,
  up: 1 << 16,
  down: 1 << 17,
  left: 1 << 18,
  right: 1 << 19,
  tab: 1 << 20,
  r: 1 << 21,
  x: 1 << 22,
  q: 1 << 23,
  p: 1 << 24,
  backspace: 1 << 25,
  click: 1 << 26,
  whammyHeld: 1 << 27,
  togglePitch: 1 << 28, // KeyT: practice pitch-correct toggle (bit 28 was free)
};

const keyMap = new Map([
  ['KeyA', { held: IN.fretHeld(0), edge: IN.fretEdge(0) }],
  ['KeyS', { held: IN.fretHeld(1), edge: IN.fretEdge(1) }],
  ['KeyD', { held: IN.fretHeld(2), edge: IN.fretEdge(2) }],
  ['KeyF', { held: IN.fretHeld(3), edge: IN.fretEdge(3) }],
  ['KeyG', { held: IN.fretHeld(4), edge: IN.fretEdge(4) }],
  ['Space', { held: IN.strumHeld, edge: IN.strumEdge }],
  // KeyJ used to be a P1 strum alternative; it is now player 2's blue
  // fret (keyMapP2 below) so the two keyboard players never collide.
  // P1 strum is Space / ShiftLeft / ShiftRight.
  ['ShiftLeft', { held: IN.strumHeld, edge: IN.strumEdge }],
  ['ShiftRight', { held: IN.strumHeld, edge: IN.strumEdge }],
  ['Enter', { held: 0, edge: IN.enter }],
  // NumpadEnter is player 2's star-power key (keyMapP2); it no longer
  // duplicates P1 Enter (menus never read the P2 mask).
  ['Escape', { held: 0, edge: IN.esc }],
  ['ArrowUp', { held: 0, edge: IN.up }],
  // ArrowDown also feeds the held whammy bit (bit 27) for sustain recharge;
  // its nav edge stays IN.down for menu navigation.
  ['ArrowDown', { held: IN.whammyHeld, edge: IN.down }],
  ['ArrowLeft', { held: 0, edge: IN.left }],
  ['ArrowRight', { held: 0, edge: IN.right }],
  ['Tab', { held: 0, edge: IN.tab }],
  ['KeyR', { held: 0, edge: IN.r }],
  ['KeyX', { held: 0, edge: IN.x }],
  ['KeyQ', { held: 0, edge: IN.q }],
  ['KeyP', { held: 0, edge: IN.p }],
  ['KeyT', { held: 0, edge: IN.togglePitch }],
  ['Backspace', { held: 0, edge: IN.backspace }],
]);

const charMap = new Map([
  ['a', keyMap.get('KeyA')], ['s', keyMap.get('KeyS')], ['d', keyMap.get('KeyD')],
  ['f', keyMap.get('KeyF')], ['g', keyMap.get('KeyG')],
  [' ', keyMap.get('Space')],
]);

// Player 2 (local multiplayer): a SECOND mask with the SAME bit layout
// as P1 (frets held 0..4, strum held 5, fret edges 8..12, strum edge
// 13, star power 22, whammy held 27), delivered per frame via the
// gh_tick_multi export (gh_set_p2_input + gh_tick on older builds).
// Frets U I O J K, strum Slash (/), star power Period (.), whammy held
// Comma (,); numpad aliases 1..5 / 0 / Enter / decimal, plus top-row
// Digit1..5 frets / Digit6 strum. None of these codes collide with P1
// keys (A S D F G, Space/Shift, arrows, X/R/Q/P). Pad BACK (button 8)
// emits the ESC pause edge on either pad.
const keyMapP2 = new Map([
  ['KeyU', { held: IN.fretHeld(0), edge: IN.fretEdge(0) }],
  ['KeyI', { held: IN.fretHeld(1), edge: IN.fretEdge(1) }],
  ['KeyO', { held: IN.fretHeld(2), edge: IN.fretEdge(2) }],
  ['KeyJ', { held: IN.fretHeld(3), edge: IN.fretEdge(3) }],
  ['KeyK', { held: IN.fretHeld(4), edge: IN.fretEdge(4) }],
  ['Slash', { held: IN.strumHeld, edge: IN.strumEdge }],
  ['Period', { held: 0, edge: IN.x }],
  ['Comma', { held: IN.whammyHeld, edge: 0 }],
  ['Numpad1', { held: IN.fretHeld(0), edge: IN.fretEdge(0) }],
  ['Numpad2', { held: IN.fretHeld(1), edge: IN.fretEdge(1) }],
  ['Numpad3', { held: IN.fretHeld(2), edge: IN.fretEdge(2) }],
  ['Numpad4', { held: IN.fretHeld(3), edge: IN.fretEdge(3) }],
  ['Numpad5', { held: IN.fretHeld(4), edge: IN.fretEdge(4) }],
  ['Numpad0', { held: IN.strumHeld, edge: IN.strumEdge }],
  ['NumpadEnter', { held: 0, edge: IN.x }],
  ['NumpadDecimal', { held: IN.whammyHeld, edge: 0 }],
  ['Digit1', { held: IN.fretHeld(0), edge: IN.fretEdge(0) }],
  ['Digit2', { held: IN.fretHeld(1), edge: IN.fretEdge(1) }],
  ['Digit3', { held: IN.fretHeld(2), edge: IN.fretEdge(2) }],
  ['Digit4', { held: IN.fretHeld(3), edge: IN.fretEdge(3) }],
  ['Digit5', { held: IN.fretHeld(4), edge: IN.fretEdge(4) }],
  ['Digit6', { held: IN.strumHeld, edge: IN.strumEdge }],
]);
const charMapP2 = new Map([
  ['u', keyMapP2.get('KeyU')], ['i', keyMapP2.get('KeyI')], ['o', keyMapP2.get('KeyO')],
  ['j', keyMapP2.get('KeyJ')], ['k', keyMapP2.get('KeyK')],
  ['/', keyMapP2.get('Slash')], ['.', keyMapP2.get('Period')], [',', keyMapP2.get('Comma')],
]);
const activeKeysP2 = new Map(); // event.code -> keyMapP2 entry
let pendingEdgesP2 = 0;

const activeKeys = new Map(); // event.code -> keyMap entry
let pendingEdges = 0;
const navQueue = [];
const NAV_EDGE_MASK = IN.up | IN.down | IN.left | IN.right | IN.tab;

function resolveKey(ev) {
  let m = keyMap.get(ev.code);
  if (!m && ev.key && ev.key.length === 1) m = charMap.get(ev.key.toLowerCase());
  return m;
}
function resolveKeyP2(ev) {
  let m = keyMapP2.get(ev.code);
  if (!m && ev.key && ev.key.length === 1) m = charMapP2.get(ev.key.toLowerCase());
  return m;
}
let mouseX = 0, mouseY = 0;

function updateMouse(ev) {
  const r = canvas.getBoundingClientRect();
  mouseX = Math.max(0, Math.min(W - 1, Math.round((ev.clientX - r.left) * W / r.width)));
  mouseY = Math.max(0, Math.min(H - 1, Math.round((ev.clientY - r.top) * H / r.height)));
}

// ---------------------------------------------------------------------------
// Audio (WebAudio)
// ---------------------------------------------------------------------------
let audioCtx = null, masterGain = null, bandGain = null, guitarGain = null, sfxGain = null, limiter = null;
let audioUnlocked = false;
let previewWanted = false;
let lastSfxGain = -1;

function ensureAudio() {
  if (!audioCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    audioCtx = new AC();
    masterGain = audioCtx.createGain();
    // sound.dtb master_volume -1.5 dB until the first gh_audio_gain poll.
    masterGain.gain.value = 0.841;
    // Peak limiter on the master bus (native host soft-clips to the
    // same effect): the stem sum peaks 1.2-1.34 FS at unity bus gains
    // on loud songs and SFX add on top, so without this the
    // destination hard-clips transients. Hard knee at -3 dBFS with a
    // 20:1 ratio leaves everything below -3 dBFS untouched.
    if (audioCtx.createDynamicsCompressor) {
      limiter = audioCtx.createDynamicsCompressor();
      limiter.threshold.value = -3;
      limiter.knee.value = 0;
      limiter.ratio.value = 20;
      limiter.attack.value = 0.002;
      limiter.release.value = 0.12;
      masterGain.connect(limiter);
      limiter.connect(audioCtx.destination);
    } else {
      masterGain.connect(audioCtx.destination);
    }
    bandGain = audioCtx.createGain();
    bandGain.gain.value = 1.0;
    bandGain.connect(masterGain);
    guitarGain = audioCtx.createGain();
    guitarGain.gain.value = 1.0;
    guitarGain.connect(masterGain);
    // SFX bus: per-frame gh_fx_gain feeds this, master feeds destination.
    sfxGain = audioCtx.createGain();
    sfxGain.gain.value = 1.0;
    sfxGain.connect(masterGain);
  }
  if (audioCtx.state === 'suspended') {
    audioCtx.resume().then(() => {
      audioUnlocked = true;
      if (previewWanted && lastPhase === 1) previewSong = -1;
    }).catch(() => {});
  } else {
    audioUnlocked = true;
  }
  return audioCtx;
}

// Stereo option (goal-practicepitch): when Blood's stereo flag is
// off (gh_stat 152), route masterGain through a splitter->0.5 gains->
// merger mono sum (both output channels carry (L+R)/2) and rely on
// Blood's mono master gain (-4 dB) for level. No-op on transitions
// only; called per frame from loop().
let monoNodes = null;
let monoWanted = null;
function setMono(mono) {
  if (!audioCtx || !masterGain || mono === monoWanted) return;
  monoWanted = mono;
  // Route the limiter (or masterGain when no compressor exists)
  // through the mono sum or straight to the destination.
  const head = limiter || masterGain;
  if (mono && !monoNodes) {
    const split = audioCtx.createChannelSplitter(2);
    const merge = audioCtx.createChannelMerger(2);
    const gl = audioCtx.createGain(); gl.gain.value = 0.5;
    const gr = audioCtx.createGain(); gr.gain.value = 0.5;
    try { head.disconnect(); } catch {}
    head.connect(split);
    split.connect(gl, 0);
    split.connect(gr, 1);
    gl.connect(merge, 0, 0); gl.connect(merge, 0, 1);
    gr.connect(merge, 0, 0); gr.connect(merge, 0, 1);
    merge.connect(audioCtx.destination);
    monoNodes = { split, merge, gl, gr };
  } else if (!mono && monoNodes) {
    try { head.disconnect(); } catch {}
    head.connect(audioCtx.destination);
    const m = monoNodes;
    monoNodes = null;
    for (const n of [m.split, m.merge, m.gl, m.gr]) { try { n.disconnect(); } catch {} }
  }
}

const songBuffers = new Map(); // id -> Promise<{band, guitar, drums, bass, rhythm, layers, durationMs}>
// Four-layer stems (tools/build_audio.py --layers): when the drums
// stem exists the song plays as per-role buffers (drums/guitar/
// bass/rhythm, disc vols/pans baked in; missing bass/rhythm/guitar
// layers decode as null and stay silent) — the roles partition the
// disc channels, so the sum is the two-stem mix. Otherwise the
// legacy band/guitar pair is used (GH2_LAYERS equivalent: delete the
// *_drums.ogg files). Gain/rate law per role mirrors
// gh.audio_events.stem_gain_milli/stem_source_rate_milli.
function stemRoles(bufs) {
  if (!bufs) return [];
  if (bufs.layers) {
    return [['drums', bufs.drums], ['guitar', bufs.guitar],
            ['bass', bufs.bass], ['rhythm', bufs.rhythm]].filter(([, b]) => b);
  }
  return [['band', bufs.band], ['guitar', bufs.guitar]].filter(([, b]) => b);
}
function loadSongBuffers(songId) {
  if (songBuffers.has(songId)) return songBuffers.get(songId);
  const p = (async () => {
    const ac = ensureAudio();
    const fetchBuf = async (name) => {
      const res = await fetch(`./data/audio/${songId}_${name}.ogg`);
      if (!res.ok) return null;
      const arr = await res.arrayBuffer();
      return await ac.decodeAudioData(arr);
    };
    const drums = await fetchBuf('drums').catch(() => null);
    if (drums) {
      const [guitar, bass, rhythm] = await Promise.all([
        fetchBuf('guitar').catch(() => null),
        fetchBuf('bass').catch(() => null),
        fetchBuf('rhythm').catch(() => null),
      ]);
      return { band: drums, guitar, drums, bass, rhythm, layers: true,
               durationMs: Math.round(drums.duration * 1000) };
    }
    const [bRes, gRes] = await Promise.all([
      fetch(`./data/audio/${songId}_band.ogg`),
      fetch(`./data/audio/${songId}_guitar.ogg`),
    ]);
    if (!bRes.ok || !gRes.ok) throw new Error(`audio fetch failed for ${songId}`);
    const [bArr, gArr] = await Promise.all([bRes.arrayBuffer(), gRes.arrayBuffer()]);
    const [band, guitar] = await Promise.all([ac.decodeAudioData(bArr), ac.decodeAudioData(gArr)]);
    return { band, guitar, drums: null, bass: null, rhythm: null, layers: false,
             durationMs: Math.round(band.duration * 1000) };
  })();
  p.catch(err => { songBuffers.delete(songId); console.warn(err); });
  songBuffers.set(songId, p);
  return p;
}

let play = {
  running: false,
  sources: [], // {src, gain, role} per sounding stem source
  roleSources: {}, // role -> BufferSourceNode (drums/guitar/bass/rhythm or band)
  roleGains: {}, // role -> per-source GainNode (preview crossfades)
  bandSource: null, // band/drums stem source (practice varispeed only)
  guitarSource: null, // lead stem source (practice speed x whammy bend)
  workletMode: false, // pitch-correct slice stretcher (pitchworklet.js) owns the stems
  workletSongId: null, // song id currently loaded into the worklet nodes
  workletLoopKey: '', // "startMs-endMs" currently loaded into the worklet nodes
  buffers: null,
  startCtx: 0,
  startsAt: 0,
  offsetMs: 0,
  frozenMs: 0,
  songId: null,
  durationMs: 0,
  loop: false,
  // Rate-aware position model for currentPlayMs(): chart position =
  // basePosMs + (ctxNow - baseCtx) * posRate, wrapped into the section
  // loop when loop bounds are set. applyPlaybackRates() re-bases this
  // whenever the band rate changes, so pause capture / hidden-tab
  // freeze stay in chart time at <100% practice speed. (The exponential
  // setTargetAtTime ramp is approximated by the new rate from the
  // re-base instant; the error is a few ms at a 10% speed step, and
  // practice judging uses Blood's own clock regardless.)
  basePosMs: 0,
  baseCtx: 0,
  posRate: 1,
  rate: 1, // band playbackRate last applied (practice speed, 1 = full)
  whammyDriftMs: 0, // integrated guitar-vs-band position drift from whammy bends; reset at every startBuffers (sources start synced), corrected in loop()
  loopStartMs: null,
  loopEndMs: null,
};

// ---------------------------------------------------------------------------
// Practice pitch-correct stretcher (goal-practicepitch): two
// AudioWorkletNodes (band/guitar) running port/web/pitchworklet.js,
// mirroring the native slice engine and the original pitch_correct
// tuning (gh_stat 52-56 + 136). Loaded lazily on the first
// pitch-correct practice run; any failure (no AudioWorklet, module
// load error) leaves permanent plain-varispeed fallback for the
// session (the pre-existing BufferSource path, pitch dropping with
// tempo — the only degradation). Buffers are copied to the worklets
// once per song (transferred Float32Array slices); seeks/params after
// that are cheap messages. The main-thread position model
// (currentPlayMs) is unchanged: it tracks the chart clock at the
// tempo ratio in both modes.
// ---------------------------------------------------------------------------
let pitchNodes = {}; // stem role -> AudioWorkletNode (band/guitar legacy, drums/bass/rhythm layers)
let pitchWorkletPromise = null;
let pitchWorkletFailed = false;
const PITCH_ROLES = ['band', 'drums', 'guitar', 'bass', 'rhythm'];

function ensurePitchWorklets() {
  if (pitchWorkletPromise || pitchWorkletFailed) return pitchWorkletPromise;
  pitchWorkletPromise = (async () => {
    if (!audioCtx || !audioCtx.audioWorklet) throw new Error('AudioWorklet unavailable');
    await audioCtx.audioWorklet.addModule('./pitchworklet.js');
    for (const role of PITCH_ROLES) {
      if (pitchNodes[role]) continue;
      const node = new AudioWorkletNode(audioCtx, 'gh-pitch-stretch', { numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [2] });
      node.onprocessorerror = (e) => console.warn('pitch worklet error', e && e.message ? e.message : e);
      node.connect(role === 'guitar' ? guitarGain : bandGain);
      pitchNodes[role] = node;
    }
    return true;
  })();
  pitchWorkletPromise.catch(err => {
    console.warn('pitch worklet unavailable; practice uses varispeed fallback:', err && err.message ? err.message : err);
    pitchWorkletFailed = true;
    pitchWorkletPromise = null;
    for (const node of Object.values(pitchNodes)) { try { node.disconnect(); } catch {} }
    pitchNodes = {};
  });
  return pitchWorkletPromise;
}

function pitchWorkletsReady() {
  return !!(pitchNodes.guitar && (pitchNodes.band || pitchNodes.drums));
}

// Practice tuning from Blood (gh_stat 52-56, 136): returns
// {correct, hop, attackMs, releaseMs, linearAttack, linearRelease} or
// null outside a pitch-correct practice run. The linear flags arrive
// as Blood's stored flags (DTB value == 0 per FUN_00121378), so actual
// linear mode is flag==0 (shipped DTB linear_*=FALSE -> exponential).
function practicePitchTuning() {
  if (!exports || typeof exports.gh_stat !== 'function') return null;
  if ((exports.gh_stat(statePtr, 149) >>> 0) !== 1) return null;
  if ((exports.gh_stat(statePtr, 46) >>> 0) !== 2) return null;
  const slice = Math.max(1, Math.min(16, exports.gh_stat(statePtr, 52) >>> 0 || 3));
  const sr = audioCtx ? audioCtx.sampleRate : 44100;
  return {
    correct: true,
    hop: Math.max(128, Math.min(2048, Math.floor(slice * (sr / 60) / 4))),
    attackMs: exports.gh_stat(statePtr, 53) >>> 0,
    releaseMs: exports.gh_stat(statePtr, 54) >>> 0,
    linearAttack: (exports.gh_stat(statePtr, 55) >>> 0) === 0,
    linearRelease: (exports.gh_stat(statePtr, 56) >>> 0) === 0,
  };
}

// Load (once per song) + seek the worklet stems and start them.
// Buffer copies are transferred (the AudioBuffers stay intact in
// play.buffers for the varispeed fallback path).
function startWorkletStems(bufs, offsetMs, loopStartMs, loopEndMs, rate, tuning) {
  const roles = stemRoles(bufs);
  if (!roles.length) return;
  const sr = roles[0][1].sampleRate;
  const refLen = roles[0][1].length;
  const loop = loopEndMs !== undefined && loopEndMs > loopStartMs;
  const loopStart = loop ? Math.floor(Math.max(0, loopStartMs) * sr / 1000) : 0;
  const loopEnd = loop ? Math.min(refLen, Math.floor(loopEndMs * sr / 1000)) : 0;
  const start = Math.floor(Math.max(0, offsetMs) * sr / 1000);
  const songChanged = play.workletSongId !== play.songId;
  const loopChanged = play.workletLoopKey !== `${loopStartMs}-${loopEndMs}`;
  for (const [role, buf] of roles) {
    const node = pitchNodes[role];
    if (!node) continue;
    if (songChanged) {
      const L = buf.getChannelData(0).slice();
      const R = buf.numberOfChannels > 1 ? buf.getChannelData(1).slice() : buf.getChannelData(0).slice();
      node.port.postMessage({ type: 'load', left: L, right: R, loopStart, loopEnd, start, sr }, [L.buffer, R.buffer]);
    } else if (loopChanged) {
      node.port.postMessage({ type: 'loop', loopStart, loopEnd, start });
    } else {
      node.port.postMessage({ type: 'seek', pos: start });
    }
  }
  if (songChanged) play.workletSongId = play.songId;
  play.workletLoopKey = `${loopStartMs}-${loopEndMs}`;
  sendPitchParams(rate, tuning);
}

function sendPitchParams(rate, tuning, whammyPitch = null) {
  if (!pitchWorkletsReady() || !tuning) return;
  let whammy = whammyPitch;
  if (whammy === null) {
    whammy = 1;
    if (exports && typeof exports.gh_whammy_pitch === 'function') {
      whammy = (exports.gh_whammy_pitch(statePtr) >>> 0) / 1000 || 1;
    }
  }
  const base = { type: 'params', correct: true, hop: tuning.hop, attackMs: tuning.attackMs, releaseMs: tuning.releaseMs, linearAttack: tuning.linearAttack, linearRelease: tuning.linearRelease };
  for (const [role, node] of Object.entries(pitchNodes)) {
    // Source rate law (stem_source_rate_milli): band-like roles run
    // at pitch 1.0 in stretch mode; the guitar role takes the bend.
    try { node.port.postMessage({ ...base, speed: rate, pitch: role === 'guitar' ? whammy : 1 }); } catch {}
  }
}

function stopWorkletStems() {
  for (const node of Object.values(pitchNodes)) {
    try { node.port.postMessage({ type: 'stop' }); } catch {}
  }
}

function sfxQueueHas(idWanted) {
  if (!exports || typeof exports.gh_audio_sfx_count !== 'function') return false;
  const n = exports.gh_audio_sfx_count(statePtr) >>> 0;
  for (let i = 0; i < n; i++) {
    if ((exports.gh_audio_sfx_id(statePtr, i) >>> 0) === idWanted) return true;
  }
  return false;
}

// Lose slow-music (game_lost -> slow_music over ~2 s): decay every
// stem's varispeed toward 0 (pitch sagging with tempo) instead of
// hard-stopping at the results transition. Pitch-correct worklet
// mode cannot varispeed to 0 (and would preserve pitch anyway), so
// there the tempo floors at 0.25 while the stem buses fade out;
// bus gains are force-reapplied at expiry (see phase 4 in loop()).
function startSlowStop(nowMs) {
  slowmoUntil = nowMs + 2500;
  if (!audioCtx || !play.running) return;
  const t = audioCtx.currentTime;
  if (play.workletMode) {
    const tuning = practicePitchTuning();
    if (tuning) sendPitchParams(0.25, tuning, 0.25);
    for (const node of [bandGain, guitarGain]) {
      try { node.gain.setTargetAtTime(0, t, 0.7); } catch {}
    }
    return;
  }
  for (const e of play.sources) {
    try { e.src.playbackRate.setTargetAtTime(0, t, 0.6); } catch {}
  }
}

function stopSources() {
  slowmoUntil = 0;
  for (const e of play.sources) {
    try { e.src.stop(); } catch {}
    try { e.gain.disconnect(); } catch {}
    try { e.src.disconnect(); } catch {}
  }
  play.sources = [];
  play.roleSources = {};
  play.roleGains = {};
  play.bandSource = null;
  play.guitarSource = null;
  if (play.workletMode) stopWorkletStems();
  play.workletMode = false;
  play.running = false;
}

// Fade a superseded preview's sources out over fadeMs (song_select
// fade_rate) instead of hard-stopping them: stop is scheduled just
// past the ramp end so the tail completes (onended frees the nodes).
function fadeOutEntries(entries, when, fadeMs) {
  for (const e of entries) {
    try {
      const g = e.gain.gain;
      g.cancelScheduledValues(when);
      g.setValueAtTime(g.value, when);
      g.linearRampToValueAtTime(0, when + fadeMs / 1000);
    } catch {}
    try { e.src.stop(when + fadeMs / 1000 + 0.05); } catch {}
  }
}

// Start both stems. `rate` is the practice varispeed ratio (1 for normal
// songs and menu preview): the band stem plays at `rate`, the guitar
// stem at `rate` x the current whammy bend, so the stems stay locked
// together at the slowed tempo. Fresh sources take these rates
// immediately (no ramp needed at a start/seek boundary).
function startBuffers(bufs, offsetMs, loopStartMs, loopEndMs, rate = 1, opts = {}) {
  if (!audioCtx || !bufs) return;
  // Preview->preview crossfade (sound.dtb song_select fade_rate):
  // opts.crossfadeMs > 0 fades the outgoing preview sources out and
  // the incoming ones in over that span instead of a hard cut. Only
  // BufferSource previews qualify (rate 1, no worklets involved).
  const crossfadeMs = opts.crossfadeMs || 0;
  const oldEntries = (crossfadeMs > 0 && play.running && !play.workletMode && play.sources.length > 0)
    ? play.sources.slice() : null;
  if (!oldEntries) stopSources();
  rate = Math.max(0.25, Math.min(1.5, rate || 1));
  let whammy = 1;
  if (exports && typeof exports.gh_whammy_pitch === 'function') {
    whammy = (exports.gh_whammy_pitch(statePtr) >>> 0) / 1000 || 1;
  }
  // A negative offset is a wait before the music (the song intro).
  const waitMs = Math.max(0, -offsetMs);
  offsetMs = Math.max(0, offsetMs);
  const when = audioCtx.currentTime + 0.02 + waitMs / 1000;
  play.waiting = waitMs > 0;
  const loop = loopEndMs !== undefined && loopEndMs > loopStartMs;
  // Pitch-correct practice stretch (goal-practicepitch): when the
  // tuning is active and the worklets are ready, the worklet nodes
  // own the stems (tempo from `rate`, pitch preserved + whammy bend
  // on the guitar). At rate 1 stretch is the identity, so plain
  // BufferSources are exact and lower-latency there. If the worklets
  // are still loading (or failed), fall through to varispeed now;
  // syncPitchWorkletMode() switches over per-frame once ready.
  const tuning = rate !== 1 ? practicePitchTuning() : null;
  if (tuning && pitchWorkletsReady()) {
    if (oldEntries) fadeOutEntries(oldEntries, when, crossfadeMs);
    startWorkletStems(bufs, offsetMs, loopStartMs, loopEndMs, rate, tuning);
    play.sources = [];
    play.roleSources = {};
    play.roleGains = {};
    play.bandSource = null;
    play.guitarSource = null;
    play.startCtx = when - offsetMs / 1000;
    play.startsAt = when;
    play.offsetMs = offsetMs;
    play.basePosMs = offsetMs;
    play.baseCtx = when;
    play.posRate = rate;
    play.rate = rate;
    play.guitarRate = rate * whammy;
    play.loopStartMs = loop ? loopStartMs : null;
    play.loopEndMs = loop ? loopEndMs : null;
    play.workletMode = true;
    play.running = true;
    play.whammyDriftMs = 0; // stems start synced; drift accumulates from bends
    return;
  }
  play.sources = [];
  play.roleSources = {};
  play.roleGains = {};
  play.bandSource = null;
  play.guitarSource = null;
  for (const [role, buffer] of stemRoles(bufs)) {
    const src = audioCtx.createBufferSource();
    src.buffer = buffer;
    const isGuitar = role === 'guitar';
    src.playbackRate.value = isGuitar ? rate * whammy : rate;
    // Per-source gain (unity normally) so preview crossfades can
    // fade this stem independently of the shared bus gains.
    const g = audioCtx.createGain();
    if (oldEntries) {
      g.gain.value = 0;
      try { g.gain.linearRampToValueAtTime(1, when + crossfadeMs / 1000); } catch { g.gain.value = 1; }
    } else {
      g.gain.value = 1;
    }
    src.connect(g);
    g.connect(isGuitar ? guitarGain : bandGain);
    if (loop) {
      src.loop = true;
      src.loopStart = Math.max(0, loopStartMs / 1000);
      src.loopEnd = Math.min(buffer.duration, loopEndMs / 1000);
    }
    const entry = { src, gain: g, role };
    src.onended = () => {
      try { g.disconnect(); } catch {}
      const ix = play.sources.indexOf(entry);
      if (ix >= 0) play.sources.splice(ix, 1);
    };
    src.start(when, Math.max(0, Math.min(buffer.duration - 0.01, offsetMs / 1000)));
    play.sources.push(entry);
    play.roleSources[role] = src;
    play.roleGains[role] = g;
    if (isGuitar) play.guitarSource = src;
    else if (!play.bandSource) play.bandSource = src;
  }
  if (oldEntries) fadeOutEntries(oldEntries, when, crossfadeMs);
  play.startCtx = when - offsetMs / 1000;
  play.startsAt = when;
  play.offsetMs = offsetMs;
  play.basePosMs = offsetMs;
  play.baseCtx = when;
  play.posRate = rate;
  play.rate = rate;
  play.guitarRate = rate * whammy;
  play.loopStartMs = loop ? loopStartMs : null;
  play.loopEndMs = loop ? loopEndMs : null;
  play.running = true;
  play.whammyDriftMs = 0; // stems start synced; drift accumulates from bends
}

function currentPlayMs() {
  if (!play.running || !audioCtx) return play.offsetMs;
  if (audioCtx.currentTime < play.startsAt) return play.waiting ? (audioCtx.currentTime - play.startsAt) * 1000 : play.offsetMs;
  let pos = play.basePosMs + (audioCtx.currentTime - play.baseCtx) * 1000 * play.posRate;
  if (play.loopStartMs !== null && play.loopEndMs > play.loopStartMs && pos >= play.loopEndMs) {
    const span = play.loopEndMs - play.loopStartMs;
    pos = play.loopStartMs + ((pos - play.loopStartMs) % span);
  }
  return Math.max(0, pos);
}

// Apply a new band/guitar playback-rate pair with smoothing (default
// ~50-60 ms tau): a practice speed step sweeps the tempo gradually on
// both stems instead of stepping (positions are continuous, so there
// is no click either way); the whammy component already ramps over
// ~1 s in Blood, so the extra lag is inaudible there. Re-bases the
// position model at the current chart position first.
function applyPlaybackRates(bandRate, guitarRate) {
  if (!audioCtx || !play.running) return;
  if (play.workletMode) {
    // Pitch-correct stretch: targets go to the worklets, which smooth
    // them per sample with the attack/release envelope. The chart
    // position model still re-bases on the tempo exactly as below.
    if (Math.abs(bandRate - (play.rate ?? 1)) <= 0.0005 &&
        Math.abs(guitarRate - (play.guitarRate ?? bandRate)) <= 0.0005) return;
    const now = audioCtx.currentTime;
    if (Math.abs(bandRate - play.posRate) > 0.0005) {
      play.basePosMs = currentPlayMs();
      play.baseCtx = now;
      play.posRate = bandRate;
    }
    const tuning = practicePitchTuning();
    // In worklet mode the caller passes the (drift-corrected)
    // whammy pitch as guitarRate: the worklet source rate is the
    // pitch itself (tempo x 1/tempo x pitch), not tempo x pitch.
    if (tuning) sendPitchParams(bandRate, tuning, guitarRate);
    play.rate = bandRate;
    play.guitarRate = guitarRate;
    return;
  }
  if (!play.sources.length) return;
  // Only schedule a new ramp when a target actually moved (the
  // scheduled setTargetAtTime keeps easing to the last target).
  if (Math.abs(bandRate - (play.rate ?? 1)) <= 0.0005 &&
      Math.abs(guitarRate - (play.guitarRate ?? bandRate)) <= 0.0005) return;
  const now = audioCtx.currentTime;
  if (Math.abs(bandRate - play.posRate) > 0.0005) {
    play.basePosMs = currentPlayMs();
    play.baseCtx = now;
    play.posRate = bandRate;
  }
  // Per-role rates (stem_source_rate_milli): the guitar role takes
  // tempo x whammy; drums/bass/rhythm (and the legacy band) take the
  // tempo. Fading-out crossfade tails are no longer in play.sources.
  for (const e of play.sources) {
    const r = e.role === 'guitar' ? guitarRate : bandRate;
    try { e.src.playbackRate.setTargetAtTime(r, now, e.role === 'guitar' ? 0.05 : 0.06); } catch {}
  }
  play.rate = bandRate;
  play.guitarRate = guitarRate;
}

// Guitar-position resync (varispeed path): a long whammy hold can
// leave the guitar stem >80 ms ahead of the band; easing that back
// at the capped correction rate would take seconds with the guitar
// audibly early meanwhile. Restart just the guitar source at the
// current band (chart) position under a 25 ms crossfade and reset
// the drift model. Mirrors the native host's g_guitar_fade in
// host.c. Returns true when a resync happened.
function resyncGuitarSource() {
  if (!audioCtx || play.workletMode || !play.buffers || !guitarGain) return false;
  const role = stemRoles(play.buffers).find(([r]) => r === 'guitar');
  if (!role) return false;
  const buf = role[1];
  const src = audioCtx.createBufferSource();
  src.buffer = buf;
  src.playbackRate.value = play.rate || 1; // neutral bend at resync time
  if (play.loopStartMs !== null && play.loopEndMs > play.loopStartMs) {
    src.loop = true;
    src.loopStart = Math.max(0, play.loopStartMs / 1000);
    src.loopEnd = Math.min(buf.duration, play.loopEndMs / 1000);
  }
  const g = audioCtx.createGain();
  const when = audioCtx.currentTime + 0.005;
  try {
    g.gain.setValueAtTime(0, when);
    g.gain.linearRampToValueAtTime(1, when + 0.025);
  } catch { g.gain.value = 1; }
  src.connect(g);
  g.connect(guitarGain);
  const posMs = currentPlayMs();
  const entry = { src, gain: g, role: 'guitar' };
  src.onended = () => {
    try { g.disconnect(); } catch {}
    const ix = play.sources.indexOf(entry);
    if (ix >= 0) play.sources.splice(ix, 1);
  };
  try {
    src.start(when, Math.max(0, Math.min(buf.duration - 0.01, posMs / 1000)));
  } catch {
    try { g.disconnect(); } catch {}
    return false;
  }
  const oldIx = play.sources.findIndex(e => e.role === 'guitar');
  const old = oldIx >= 0 ? play.sources[oldIx] : null;
  if (oldIx >= 0) play.sources[oldIx] = entry;
  else play.sources.push(entry);
  play.roleSources.guitar = src;
  play.roleGains.guitar = g;
  play.guitarSource = src;
  if (old) {
    try { old.gain.gain.setTargetAtTime(0, when, 0.01); } catch {}
    try { old.src.stop(when + 0.05); } catch {}
  }
  play.whammyDriftMs = 0;
  return true;
}

// Per-frame mode sync for the pitch-correct worklets: switch the
// running stems to the stretch engine when a pitch-correct practice
// run wants it (worklets ready, tempo != 1), and back to BufferSource
// varispeed when it stops wanting it (T toggle off, speed back to
// 100%, leaving practice). Switches re-seek to Blood's practice clock
// (gh_stat 98) so chart sync is preserved across the hand-over.
function syncPitchWorkletMode(phase) {
  if (!audioCtx || !play.running || !play.buffers) return;
  const practMode = exports && typeof exports.gh_stat === 'function' && (exports.gh_stat(statePtr, 46) >>> 0) === 2;
  const tuning = (phase === 2 || phase === 3) ? practicePitchTuning() : null;
  const rateNow = practMode ? Math.max(50, Math.min(100, exports.gh_stat(statePtr, 95) >>> 0)) / 100 : 1;
  const want = !!(tuning && practMode && Math.abs(rateNow - 1) > 0.0005 && pitchWorkletsReady());
  if (want && !play.workletMode) {
    const pS = exports.gh_stat(statePtr, 96) >>> 0;
    const pE = exports.gh_stat(statePtr, 97) >>> 0;
    const clock = exports.gh_stat(statePtr, 98) >>> 0;
    startBuffers(play.buffers, clock, pS, pE, rateNow);
  } else if (!want && play.workletMode) {
    const pS = exports.gh_stat(statePtr, 96) >>> 0;
    const pE = exports.gh_stat(statePtr, 97) >>> 0;
    const clock = practMode ? (exports.gh_stat(statePtr, 98) >>> 0) : Math.round(currentPlayMs());
    if (practMode && pE > pS) startBuffers(play.buffers, clock, pS, pE, rateNow);
    else startBuffers(play.buffers, clock, undefined, undefined, rateNow);
  }
}

let playToken = 0;
async function startGameAudio(songId, offsetMs, loopStartMs, loopEndMs, rate = 1, onReady = null) {
  stopSources();
  previewWanted = false;
  previewToken++;
  const token = ++playToken;
  const bufs = await loadSongBuffers(songId);
  // A newer load/preview superseded this one while decoding: do not start
  // stale sources (the newer path owns playback and gh_audio_ready).
  if (token !== playToken) return { ok: false, stale: true };
  if (!audioCtx) return { ok: false };
  play.buffers = bufs;
  play.songId = songId;
  play.durationMs = bufs.durationMs;
  // The core picks the intro when it is told the audio is ready; the music
  // starts when that intro ends.
  if (onReady) offsetMs = -onReady(bufs.durationMs);
  startBuffers(bufs, offsetMs, loopStartMs, loopEndMs, rate);
  return { ok: true, durationMs: bufs.durationMs };
}

async function startPreview(songId, p0, p1) {
  if (!audioCtx || audioCtx.state !== 'running') { previewWanted = true; return; }
  previewWanted = false;
  playToken++;
  const token = ++previewToken;
  try {
    const bufs = await loadSongBuffers(songId);
    if (token !== previewToken || lastPhase !== 1) return;
    // Suppression raised while decoding (metamusic/credits owns the
    // screen now): do not start a preview nobody will stop this
    // frame. The suppress branch in loop() also bumps previewToken.
    if (exports && typeof exports.gh_stat === 'function' && exports.gh_stat(statePtr, 137) !== 0) return;
    // Preview->preview crossfade (sound.dtb song_select fade_rate
    // 1.0): only when a looped preview of a different song is sounding.
    const crossfade = play.running && play.loop && play.songId && play.songId !== songId;
    play.buffers = bufs;
    play.songId = songId;
    play.durationMs = bufs.durationMs;
    startBuffers(bufs, p0, p0, p1, 1, { crossfadeMs: crossfade ? 1000 : 0 }); // preview always at full speed
    play.loop = true;
  } catch (e) { console.warn(e); }
}

// ---------------------------------------------------------------------------
// SFX (audio-engine + real SFX integration): one-shots/loops from
// ./data/sfx/<name>.ogg, driven by the Blood event queue
// (gh.audio_events, drained once per frame in loop()). Mirror of the ID
// table in port/src/audio_events.blood and SFX_EVENTS in
// port/native/main.c: semantic IDs play the real decoded files from
// tools/build_sfx_assets.py (sfx_meta.blood). Dynamic crowd IDs
// 100..131 (start) / 200..231 (stop) encode venue*4+state and resolve
// to `<venue>_crowd_<state>` generatively. Missing files cache as null
// and stay silent, so a build without data/sfx/ assets still runs. See
// docs/audio_sfx_integration.md.
// ---------------------------------------------------------------------------
// Gains mirror gh.audio_events.sfx_gain_milli (permille / 1000): menu
// cues softened off the old flat 0.9, miss/streak cues kept clear of
// the stems, star sparkle/loop follow the manifest layer volumes,
// crowd bed subtle. All still scale through the fx (sfxGain) and
// master gains, so mute_fx silences them.
const SFX_EVENTS = {
  1: { name: 'button_toggle1', gain: 0.55 },
  2: { name: 'button_select1', gain: 0.6 },
  3: { name: 'button_back1', gain: 0.6 },
  4: { name: 'sp_gemhit_elec1', gain: 0.45 }, // measured file RMS -21 dBFS: 0.25 sat ~21 dB under the stems in star power; host boost over the 250 permille bank value (native mirrors)
  5: { name: 'miss_chink4', gain: 0.85 },
  6: { name: 'miss_chink5', gain: 0.8 },
  7: { name: 'sp_available', gain: 0.65, pan: 0.25 }, // manifest dominant layer pan
  8: { name: 'sp_deployed', gain: 0.6 },
  9: { name: 'sp_depleted', gain: 0.75, pan: 0.25 }, // manifest dominant layer pan
  10: { name: 'button_back1', gain: 0.6 },
  11: { name: 'button_select1', gain: 0.6 },
  12: { name: 'song_lose1', gain: 0.72 },
  13: { name: 'flush', gain: 0.65 },
  14: { name: 'slider_crowd1', gain: 0.45 },
  15: { name: 'track_exp', gain: 0.6 },
  16: { name: 'button_error', gain: 0.65 },
  17: { name: 'button_play1', gain: 0.7 },
  18: { name: 'slider_band1', gain: 0.65 },
  19: { name: 'slider_gtr1', gain: 0.65 },
  20: { name: 'meta_crowdlp1', gain: 0.24, loop: true, fadeMs: 1000 },
  21: { name: 'meta_crowdlp1', stop: true },
  22: { name: 'sp_deploystart', gain: 0.4, loop: true },
  23: { name: 'sp_deploystart', stop: true },
  24: { name: 'slider_crowd1', gain: 0.5 },
  // Legacy fixed menu-music IDs (Blood now emits the dynamic
  // metaloop rotation 300..308; gain is synth.dtb metamusic -6 dB).
  25: { name: 'metaloop1_warpigs', gain: 0.501, loop: true, fadeMs: 1000 },
  26: { name: 'metaloop1_warpigs', stop: true },
  27: { name: 'streak_broken_2x', gain: 0.4 },
  28: { name: 'streak_broken_3x', gain: 0.5 },
  29: { name: 'streak_broken_4x', gain: 0.65 },
  30: { name: 'tutorial/eng/v10001', gain: 0.9 },
  // g3-audioevents gameplay additions (Blood gains 790/250/800
  // permille; gemhit sparkles carry the same measured host boost
  // as legacy ID 4 -- file RMS ~-21 dBFS sits ~21 dB under full
  // stems at 0.25).
  31: { name: 'sp_awarded1', gain: 0.79 },
  32: { name: 'sp_awarded2', gain: 0.79 },
  33: { name: 'sp_awarded3', gain: 0.79 },
  34: { name: 'sp_awarded4', gain: 0.79 },
  35: { name: 'sp_gemhit1', gain: 0.45 },
  36: { name: 'sp_gemhit2', gain: 0.45 },
  37: { name: 'sp_gemhit3', gain: 0.45 },
  38: { name: 'sp_gemhit4', gain: 0.45 },
  39: { name: 'meter_slide', gain: 0.8 },
  // Panel loops (goal-audio): credits stream, tutorial bkgd_music
  // centre layer, multiplayer postshow_loop, campaign wingame.
  // fadeMs honours synth.dtb fade_rate 1.0 on in/out ramps.
  55: { name: 'credits', gain: 0.501, loop: true, fadeMs: 1000 },
  56: { name: 'credits', stop: true },
  57: { name: 'bkgd_music', gain: 0.5, loop: true, fadeMs: 1000 },
  58: { name: 'bkgd_music', stop: true },
  59: { name: 'postshow_loop', gain: 0.6, loop: true, fadeMs: 1000 },
  60: { name: 'postshow_loop', stop: true },
  61: { name: 'wingame', gain: 0.794, loop: true, fadeMs: 1000 },
  62: { name: 'wingame', stop: true },
  // Tutorial lesson-intro VO (40..53): flat lessons basic 0..5,
  // star-power 0..3, advanced 0..3 (first stream of each lesson's
  // tutorial_vo.dtb key; see gh.audio_events.tutorial_lesson_vo_name).
  // ID 54 (SFX_TUTORIAL_STOP) is handled in dispatchSfx, not here.
  40: { name: 'tutorial/eng/v10101', gain: 0.9 },
  41: { name: 'tutorial/eng/v10201', gain: 0.9 },
  42: { name: 'tutorial/eng/v10301', gain: 0.9 },
  43: { name: 'tutorial/eng/v10401', gain: 0.9 },
  44: { name: 'tutorial/eng/v10501', gain: 0.9 },
  45: { name: 'tutorial/eng/v10601', gain: 0.9 },
  46: { name: 'tutorial/eng/v20101', gain: 0.9 },
  47: { name: 'tutorial/eng/v20103', gain: 0.9 },
  48: { name: 'tutorial/eng/v20201', gain: 0.9 },
  49: { name: 'tutorial/eng/v20301', gain: 0.9 },
  50: { name: 'tutorial/eng/v30101', gain: 0.9 },
  51: { name: 'tutorial/eng/v30201', gain: 0.9 },
  52: { name: 'tutorial/eng/v30301', gain: 0.9 },
  53: { name: 'tutorial/eng/v30401', gain: 0.9 },
  // Goal-practicepitch additions (renumbered 64-75 to avoid the panel
  // loop cues 55-62; mirror audio_events.blood/main.c). ID 67
  // (SFX_TUTORIAL_BACKING_STOP) is handled in dispatchSfx.
  64: { name: 'tutorial102', gain: 0.35, loop: true, fadeMs: 1000 },
  65: { name: 'tutorial202', gain: 0.35, loop: true, fadeMs: 1000 },
  66: { name: 'tutorial205', gain: 0.35, loop: true, fadeMs: 1000 },
  68: { name: 'track_unfurl', gain: 0.6 },
  69: { name: 'track_exp', gain: 0.6 },
  // goal2-tutorialplus: bkgd_music cue's hum layer (-18 dB) + wrapup stings.
  76: { name: 'bkgd_hum', gain: 0.126, loop: true, fadeMs: 1000 },
  77: { name: 'bkgd_hum', stop: true },
  78: { name: 's19901', gain: 0.8 },
  79: { name: 's19902', gain: 0.8 },
  70: { name: 'meta_people1', gain: 0.35 },
  71: { name: 'meta_people2', gain: 0.35 },
  72: { name: 'meta_people3', gain: 0.35 },
  73: { name: 'meta_people4', gain: 0.35 },
  74: { name: 'meta_people5', gain: 0.35 },
  75: { name: 'meta_people6', gain: 0.35 },
  63: { name: 'tuning_complete', gain: 0.9 },
  // Tutorial bkgd_hum side layers (-18 dB) under bkgd_music: one
  // centred loop is per-ear identical to the hard-L/R layer pair.
  76: { name: 'bkgd_hum', gain: 0.126, loop: true, fadeMs: 1000 },
  77: { name: 'bkgd_hum', stop: true },
};
// Dynamic crowd-loop ranges (mirror of audio_events CROWD_STATE_*).
// CROWD_GAINS[venue][state] mirrors crowd_loop_gain_milli: venue dtb
// stream volume (docs/sfx_audio_manifest.md) + sound.dtb crowd_volume
// -2 dB, linear. A subtle bed (0.158..0.398), not the old flat gains.
const CROWD_VENUES = ['battle', 'small1', 'small2', 'big', 'theatre', 'fest', 'arena', 'stone'];
const CROWD_STATES = ['danger', 'poor', 'norm', 'good'];
const CROWD_GAINS = [
  [0.398, 0.335, 0.282, 0.282], // battle   (-6, -7.5, -9, -9 dB)
  [0.282, 0.282, 0.211, 0.282], // small1   (-9, -9, -11.5, -9)
  [0.237, 0.299, 0.2, 0.299],   // small2   (-10.5, -8.5, -12, -8.5)
  [0.237, 0.237, 0.158, 0.237], // big      (-10.5, -10.5, -14, -10.5)
  [0.237, 0.237, 0.2, 0.282],   // theatre  (-10.5, -10.5, -12, -9)
  [0.2, 0.2, 0.2, 0.282],       // fest     (-12, -12, -12, -9)
  [0.2, 0.2, 0.2, 0.2],         // arena    (-12 x4)
  [0.237, 0.237, 0.158, 0.237], // stone    (-10.5, -10.5, -14, -10.5)
];
function crowdNameFor(id) {
  let ix = -1, stop = false;
  if (id >= 100 && id < 132) ix = id - 100;
  else if (id >= 200 && id < 232) { ix = id - 200; stop = true; }
  if (ix < 0) return null;
  return { name: `${CROWD_VENUES[Math.floor(ix / 4)]}_crowd_${CROWD_STATES[ix % 4]}`, gain: CROWD_GAINS[Math.floor(ix / 4)][ix % 4], stop, loop: true, fadeMs: 1000 };
}
// Dynamic metamusic / encore / crowd-intro ranges (mirror of
// gh.audio_events): metaloop 300..308/400..408 (synth.dtb order,
// -6 dB), encore intro 500..507/600..607, crowd intro one-shots
// 700..707, encore outro 800..807/900..907 with venue-dtb loop_ms
// windows (seconds here for AudioBufferSourceNode loopStart/End).
const METALOOP_NAMES = ['metaloop1_warpigs', 'metaloop2_psycho', 'metaloop3_whowas',
  'metaloop_artillery', 'metaloop_crowns', 'metaloop_ftk', 'metaloop_hoods',
  'metaloop_rawdog', 'metaloop_voivod'];
const CROWD_INTRO_GAINS = [0.316, 0.316, 0.794, 0.316, 0.316, 0.316, 0.316, 0.473];
// Crowd Peak gains (venue Peak vol + crowd bus, mirrors
// gh.audio_events.crowd_peak_gain_milli). Peak plays the `good` file.
// Pan tokens clamp to the identity channel pair -> centred (see
// gh.audio_events.crowd_pan_centi), so no panner is applied.
const CROWD_PEAK_GAINS = [0.398, 0.398, 0.354, 0.316, 0.354, 0.316, 0.237, 0.316];
// Crowd reactions (132+venue*6+kind): venue-bank upto/dnto samples.
const CROWD_REACTION_PREFIX = ['crowd_v1_', 'crowd_v2_', 'crowd_s2_', 'crowd_v3_', 'crowd_v4_', 'crowd_v5_', 'crowd_v6_', 'crowd_v5_'];
const CROWD_REACTION_SUFFIX = ['upto_poor1', 'upto_norm1', 'upto_good1', 'dnto_danger1', 'dnto_poor1', 'dnto_norm1'];
const CROWD_REACTION_GAINS = [
  [0.318, 0.318, 0.318, 0.280, 0.278, 0.238],
  [0.278, 0.278, 0.397, 0.318, 0.278, 0.278],
  [0.278, 0.278, 0.397, 0.318, 0.278, 0.278],
  [0.238, 0.318, 0.357, 0.318, 0.278, 0.238],
  [0.318, 0.278, 0.437, 0.318, 0.318, 0.199],
  [0.278, 0.278, 0.357, 0.238, 0.238, 0.238],
  [0.318, 0.318, 0.397, 0.238, 0.238, 0.238],
  [0.278, 0.278, 0.357, 0.238, 0.238, 0.238],
];
// Crowd-win one-shots (232+venue, g3-audioevents; venue-bank
// crowd_win cues at 0.65, Blood GAIN_CROWD_WIN_MILLI).
const CROWD_WIN_STEMS = ['crowd_v1_win', 'crowd_v2_win', 'crowd_s2_win', 'crowd_v3_win', 'crowd_v4_win', 'crowd_v5_win', 'crowd_v6_win', 'crowd_v5_win'];
// Star-mode claps (309+venue*6+variant, g3-audioevents): per-venue
// gains mirror clap_gain_milli (bank cue layer averages).
const CLAP_STEM_PREFIX = ['clap_v1_', 'clap_v2_', 'clap_s2_', 'clap_v3_', 'clap_v4_', 'clap_v5_', 'clap_v6_', 'clap_v5_'];
const CLAP_GAINS = [0.4, 0.55, 0.55, 0.6, 0.35, 0.3, 0.3, 0.3];
const ENCORE_OUTRO_LOOP_S = [
  [19.469, 40.054], [10.123, 24.613], [19.342, 40.007], [22.105, 40.867],
  [16.253, 35.874], [11.470, 27.167], [21.362, 32.324], [19.969, 42.201],
];
function dynNameFor(id) {
  if (id >= 300 && id < 309) return { name: METALOOP_NAMES[id - 300], gain: 0.501, loop: true, fadeMs: 1000 };
  if (id >= 400 && id < 409) return { name: METALOOP_NAMES[id - 400], stop: true };
  if (id >= 500 && id < 508) return { name: `${CROWD_VENUES[id - 500]}_encore_intro`, gain: 0.794, loop: true, fadeMs: 1000 };
  if (id >= 600 && id < 608) return { name: `${CROWD_VENUES[id - 600]}_encore_intro`, stop: true };
  if (id >= 700 && id < 708) return { name: `${CROWD_VENUES[id - 700]}_crowd_intro`, gain: CROWD_INTRO_GAINS[id - 700] };
  if (id >= 800 && id < 808) {
    const w = ENCORE_OUTRO_LOOP_S[id - 800];
    return { name: `${CROWD_VENUES[id - 800]}_encore_outro`, gain: 0.794, loop: true, fadeMs: 1000, loopStartS: w[0], loopEndS: w[1] };
  }
  if (id >= 900 && id < 908) return { name: `${CROWD_VENUES[id - 900]}_encore_outro`, stop: true };
  if (id >= 240 && id < 248) return { name: `${CROWD_VENUES[id - 240]}_crowd_good`, gain: CROWD_PEAK_GAINS[id - 240], loop: true, fadeMs: 1000 };
  if (id >= 248 && id < 256) return { name: `${CROWD_VENUES[id - 248]}_crowd_good`, stop: true };
  return null;
}
const SFX_MAX_VOICES = 16;
const sfxCache = new Map(); // name -> Promise<AudioBuffer|null>
const sfxLoops = new Map(); // name -> {src, gain, panner, fadeMs}
// Loops fading out (kept alive past their ramp so a same-name
// restart -- crowd Good<->Peak is one file at two gains, stop+start
// arrives in the same drain -- can revive the voice at its current
// position with the new gain instead of restarting the file).
const sfxFadingLoops = new Map(); // name -> {src, gain, panner, fadeMs, timer}
// Loop generation per name: a stop that arrives while a loop file is
// still loading bumps it, so the pending play aborts instead of
// starting a loop nobody will stop (e.g. first-ever ENTER on the
// title screen queues metaloop start+stop in the same frame).
const sfxLoopGen = new Map();
// Active one-shot voices in start order (Set iteration is insertion
// ordered): doubles as the polyphony counter and the steal queue.
const sfxActiveVoices = new Set();

function loadSfx(name) {
  if (sfxCache.has(name)) return sfxCache.get(name);
  const p = (async () => {
    try {
      const res = await fetch(`./data/sfx/${name}.ogg`);
      if (!res.ok) throw new Error(`sfx fetch failed for ${name} (${res.status})`);
      const arr = await res.arrayBuffer();
      const ac = ensureAudio();
      if (!ac) return null;
      return await ac.decodeAudioData(arr);
    } catch (err) {
      console.warn(`sfx: ${name}.ogg unavailable, silent (${err && err.message ? err.message : err})`);
      return null;
    }
  })();
  sfxCache.set(name, p);
  return p;
}

// Tutorial VO one-shots are tracked so SFX_TUTORIAL_STOP (lesson
// detail back-out, or the pre-play stop before a new lesson line) can
// silence them, including a line still decoding (generation guard).
const tutorialVoices = new Set(); // {src, gain}
let tutorialVoGen = 0;

function stopTutorialVo() {
  tutorialVoGen++;
  for (const e of [...tutorialVoices]) {
    tutorialVoices.delete(e);
    sfxActiveVoices.delete(e);
    try { e.src.stop(); } catch {}
    cleanupSfxEntry(e);
  }
}

function cleanupSfxEntry(e) {
  try { e.gain.disconnect(); } catch {}
  if (e.panner) { try { e.panner.disconnect(); } catch {} }
}

function setLoopWindow(src, loopStartS, loopEndS) {
  if (loopStartS !== null && loopEndS !== null && loopEndS > loopStartS) {
    try { src.loopStart = loopStartS; src.loopEnd = loopEndS; } catch {}
  }
}

// A loop start for a name that is already sounding (live) or fading
// out: retarget/revive that voice with the new gain instead of
// ignoring the start or stacking a second copy of the file. Crowd
// Good<->Peak transitions are exactly this (same <venue>_crowd_good
// file, different gain, stop+start in one drain), so the bed keeps
// its playback position and only its level changes.
function adoptExistingLoop(name, gain, fadeMs, loopStartS, loopEndS) {
  if (!audioCtx) return false;
  const t = audioCtx.currentTime;
  const live = sfxLoops.get(name);
  if (live) {
    try {
      const p = live.gain.gain;
      p.cancelScheduledValues(t);
      p.setTargetAtTime(gain, t, 0.03);
    } catch {}
    live.fadeMs = fadeMs;
    setLoopWindow(live.src, loopStartS, loopEndS);
    return true;
  }
  const fading = sfxFadingLoops.get(name);
  if (fading) {
    clearTimeout(fading.timer);
    sfxFadingLoops.delete(name);
    try {
      const p = fading.gain.gain;
      p.cancelScheduledValues(t);
      p.setTargetAtTime(gain, t, Math.max(0.02, (fadeMs || 300) / 3000));
    } catch {}
    setLoopWindow(fading.src, loopStartS, loopEndS);
    sfxLoops.set(name, { src: fading.src, gain: fading.gain, panner: fading.panner || null, fadeMs });
    return true;
  }
  return false;
}

async function playSfx(name, gain = 1, loop = false, opts = {}) {
  const { fadeMs = 0, loopStartS = null, loopEndS = null, pan = 0 } = opts;
  if (!audioCtx || !sfxGain) return;
  // Loop already sounding/fading: retarget in place (no decode wait).
  if (loop && adoptExistingLoop(name, gain, fadeMs, loopStartS, loopEndS)) return;
  const gen = sfxLoopGen.get(name) || 0;
  const isTutorial = name.startsWith('tutorial/');
  const tutGen = tutorialVoGen;
  const buf = await loadSfx(name);
  if (!buf || !audioCtx || !sfxGain) return;
  if (loop && adoptExistingLoop(name, gain, fadeMs, loopStartS, loopEndS)) return;
  if (loop && (sfxLoopGen.get(name) || 0) !== gen) return; // stopped while loading
  if (isTutorial && tutGen !== tutorialVoGen) return; // VO stopped while loading
  if (!loop && sfxActiveVoices.size >= SFX_MAX_VOICES) {
    // Polyphony full: steal the oldest one-shot (insertion order)
    // rather than dropping this cue (a missed miss/star cue is the
    // worst outcome; the stolen voice is the longest-running).
    for (const oldest of sfxActiveVoices) {
      sfxActiveVoices.delete(oldest);
      tutorialVoices.delete(oldest);
      try { oldest.src.stop(); } catch {}
      cleanupSfxEntry(oldest);
      break;
    }
  }
  const src = audioCtx.createBufferSource();
  src.buffer = buf;
  src.loop = loop;
  if (loop) setLoopWindow(src, loopStartS, loopEndS); // venue-dtb encore_outro window
  const g = audioCtx.createGain();
  if (fadeMs > 0) {
    // synth.dtb fade_rate 1.0: linear ramp over fadeMs (mirrors the
    // native host envelope; stopSfxLoop ramps back down).
    g.gain.value = 0;
    try { g.gain.linearRampToValueAtTime(gain, audioCtx.currentTime + fadeMs / 1000); } catch { g.gain.value = gain; }
  } else {
    g.gain.value = gain;
  }
  src.connect(g);
  // Per-event stereo pan (bank layer pans, mostly centred; see
  // gh.audio_events.sfx_pan_centi). Centred voices skip the panner.
  let panner = null;
  if (pan) {
    panner = audioCtx.createStereoPanner ? audioCtx.createStereoPanner() : null;
    if (panner) {
      panner.pan.value = Math.max(-1, Math.min(1, pan));
      g.connect(panner);
      panner.connect(sfxGain);
    } else {
      g.connect(sfxGain);
    }
  } else {
    g.connect(sfxGain);
  }
  const entry = { src, gain: g, panner };
  if (loop) {
    sfxLoops.set(name, { src, gain: g, panner, fadeMs });
    src.onended = () => {
      if (sfxLoops.get(name)?.src === src) sfxLoops.delete(name);
      if (sfxFadingLoops.get(name)?.src === src) sfxFadingLoops.delete(name);
      cleanupSfxEntry(entry);
    };
  } else {
    sfxActiveVoices.add(entry);
    if (isTutorial) tutorialVoices.add(entry);
    src.onended = () => {
      sfxActiveVoices.delete(entry);
      tutorialVoices.delete(entry);
      cleanupSfxEntry(entry);
    };
  }
  try {
    src.start();
  } catch {
    // Never started: drop the tracking so it cannot leak a voice
    // slot or a phantom loop entry (onended will not fire).
    if (loop) sfxLoops.delete(name);
    else { sfxActiveVoices.delete(entry); tutorialVoices.delete(entry); }
    cleanupSfxEntry(entry);
  }
}

function stopSfxLoop(name) {
  sfxLoopGen.set(name, (sfxLoopGen.get(name) || 0) + 1);
  const e = sfxLoops.get(name);
  if (!e) return;
  sfxLoops.delete(name);
  const fadeMs = e.fadeMs || 0;
  if (fadeMs > 0 && audioCtx) {
    // Ramp out over the same fade span instead of stopping cold
    // (synth.dtb fade_rate). The source is NOT stopped at the ramp
    // end yet: it parks in sfxFadingLoops (silent) for a short grace
    // window so a same-name restart in the same drain revives it in
    // place (adoptExistingLoop); the timer stops it for real.
    const t = audioCtx.currentTime;
    try {
      e.gain.gain.cancelScheduledValues(t);
      e.gain.gain.setValueAtTime(e.gain.gain.value, t);
      e.gain.gain.linearRampToValueAtTime(0, t + fadeMs / 1000);
    } catch {
      try { e.src.stop(); } catch {}
      cleanupSfxEntry(e);
      return;
    }
    const timer = setTimeout(() => {
      if (sfxFadingLoops.get(name)?.src === e.src) sfxFadingLoops.delete(name);
      try { e.src.stop(); } catch {}
      cleanupSfxEntry(e);
    }, fadeMs + 350);
    sfxFadingLoops.set(name, { src: e.src, gain: e.gain, panner: e.panner || null, fadeMs, timer });
    return;
  }
  try { e.src.stop(); } catch {}
  cleanupSfxEntry(e);
}

function dispatchSfx(id) {
  if (id === 54) { stopTutorialVo(); return; } // SFX_TUTORIAL_STOP
  if (id === 67) { // SFX_TUTORIAL_BACKING_STOP
    stopSfxLoop('tutorial102');
    stopSfxLoop('tutorial202');
    stopSfxLoop('tutorial205');
    stopSfxLoop('bkgd_hum');
    return;
  }
  // Dynamic tutorial VO (1000..1124): stream index into TUT_VO_IDS
  // (sfx_meta.TUTORIAL_FILE order; gh.audio_events.SFX_TUTORIAL_VO_*).
  if (id >= 1000 && id < 1000 + TUT_VO_IDS.length) {
    playSfx(`tutorial/eng/${TUT_VO_IDS[id - 1000]}`, 0.9, false);
    return;
  }
  const crowd = crowdNameFor(id);
  if (crowd) {
    if (crowd.stop) stopSfxLoop(crowd.name);
    else playSfx(crowd.name, crowd.gain, true, { fadeMs: crowd.fadeMs || 0 });
    return;
  }
  const dyn = dynNameFor(id);
  if (dyn) {
    if (dyn.stop) stopSfxLoop(dyn.name);
    else playSfx(dyn.name, dyn.gain, !!dyn.loop, dyn);
    return;
  }
  // Crowd-win one-shots (232..239, g3-audioevents).
  if (id >= 232 && id < 240) {
    playSfx(CROWD_WIN_STEMS[id - 232], 0.65, false);
    return;
  }
  // Star-mode claps (309..356, g3-audioevents): one short centred
  // voice per beat at the per-venue clap gain.
  if (id >= 309 && id < 357) {
    const ix = id - 309;
    playSfx(`${CLAP_STEM_PREFIX[Math.floor(ix / 6)]}${(ix % 6) + 1}`, CLAP_GAINS[Math.floor(ix / 6)], false);
    return;
  }
  // Crowd reactions (132..179) and big-note variants (260..299).
  if (id >= 132 && id < 180) {
    const ix = id - 132;
    playSfx(`${CROWD_REACTION_PREFIX[Math.floor(ix / 6)]}${CROWD_REACTION_SUFFIX[ix % 6]}`,
            CROWD_REACTION_GAINS[Math.floor(ix / 6)][ix % 6], false);
    return;
  }
  if (id >= 260 && id < 300) {
    const ix = id - 260;
    playSfx(`blewbignote_v${Math.floor(ix / 5) + 1}_${(ix % 5) + 1}`, 0.6, false);
    return;
  }
  const ev = SFX_EVENTS[id];
  if (!ev) return;
  if (ev.stop) stopSfxLoop(ev.name);
  else playSfx(ev.name, ev.gain || 1, !!ev.loop, ev);
}

function drainSfx() {
  if (!exports || typeof exports.gh_audio_sfx_count !== 'function') return;
  const n = exports.gh_audio_sfx_count(statePtr) >>> 0;
  if (!n) return;
  for (let i = 0; i < n; i++) dispatchSfx(exports.gh_audio_sfx_id(statePtr, i) >>> 0);
  exports.gh_audio_sfx_drain(statePtr, n);
}

// ---------------------------------------------------------------------------
// Input
// ---------------------------------------------------------------------------
window.addEventListener('keydown', ev => {
  ensureAudio();
  // Name-entry text channel (profile/high-score): forward typed codes to
  // Blood only while a text-entry screen is active (gh_stat 141), so
  // gameplay keys never leak stale characters into the next entry.
  if (exports && typeof exports.gh_text_input === 'function' && typeof exports.gh_stat === 'function' && exports.gh_stat(statePtr, 160)) {
    if (ev.key && ev.key.length === 1) {
      const c = ev.key.charCodeAt(0);
      if (c >= 32 && c <= 126) exports.gh_text_input(statePtr, c);
    } else if (ev.code === 'Enter') exports.gh_text_input(statePtr, 10);
    else if (ev.code === 'Backspace') exports.gh_text_input(statePtr, 8);
  }
  const m = resolveKey(ev);
  const m2 = resolveKeyP2(ev);
  if (m || m2 || ev.code === 'Tab' || ev.code === 'Backspace') ev.preventDefault();
  if (m) {
    const isNav = (m.edge & NAV_EDGE_MASK) !== 0;
    if (!ev.repeat || isNav) {
      activeKeys.set(ev.code, m);
      if (isNav) navQueue.push(m.edge); else pendingEdges |= m.edge;
    }
  }
  if (m2 && !ev.repeat) {
    activeKeysP2.set(ev.code, m2);
    pendingEdgesP2 |= m2.edge;
  }
});
window.addEventListener('keyup', ev => {
  activeKeys.delete(ev.code);
  activeKeysP2.delete(ev.code);
});
window.addEventListener('blur', () => { activeKeys.clear(); activeKeysP2.clear(); });
canvas.addEventListener('pointermove', updateMouse);
canvas.addEventListener('pointerdown', ev => {
  ev.preventDefault();
  ensureAudio();
  canvas.focus();
  updateMouse(ev);
  pendingEdges |= IN.click;
});
canvas.addEventListener('contextmenu', ev => ev.preventDefault());
canvas.addEventListener('wheel', ev => {
  ev.preventDefault();
  if (ev.deltaY > 0) navQueue.push(IN.down);
  else if (ev.deltaY < 0) navQueue.push(IN.up);
}, { passive: false });

// Game controllers (Gamepad API, standard mapping): pads[0] drives
// player 1, pads[1] player 2, merged into the same mask layout as
// the keyboards (frets 0..4, strum RB(5), star START(9)/RS(11),
// whammy LT axis/LS(10), d-pad nav 12..15, BACK(8) = ESC pause edge).
// Mirrors native/host.c.
const padPrevHeld = [0, 0];
function padMask(slot) {
  if (!navigator.getGamepads) return 0;
  let pad = null;
  try { pad = navigator.getGamepads()[slot]; } catch { return 0; }
  if (!pad) { padPrevHeld[slot] = 0; return 0; }
  const btn = i => !!(pad.buttons[i] && pad.buttons[i].pressed);
  let held = 0;
  if (btn(0)) held |= 1 << 0;
  if (btn(1)) held |= 1 << 1;
  if (btn(2)) held |= 1 << 2;
  if (btn(3)) held |= 1 << 3;
  if (btn(4)) held |= 1 << 4;
  if (btn(5)) held |= IN.strumHeld;
  if (btn(9) || btn(11)) held |= IN.x;
  if (btn(8)) held |= IN.esc;
  if (btn(12)) held |= IN.up;
  if (btn(13)) held |= IN.down;
  if (btn(14)) held |= IN.left;
  if (btn(15)) held |= IN.right;
  let out = held & 63;
  if ((pad.axes[4] || 0) > 0.5 || btn(10)) out |= IN.whammyHeld;
  const nb = held & ~padPrevHeld[slot];
  out |= (nb & 31) << 8;
  if (nb & IN.strumHeld) out |= IN.strumEdge;
  out |= nb & (IN.x | IN.up | IN.down | IN.left | IN.right | IN.esc);
  padPrevHeld[slot] = held;
  return out >>> 0;
}

function collectInput() {
  let held = 0;
  for (const m of activeKeys.values()) held |= m.held;
  let input = (held | pendingEdges) >>> 0;
  pendingEdges = 0;
  if (navQueue.length) input |= navQueue.shift();
  input = (input | padMask(0)) >>> 0;
  return input;
}

// Player-2 mask: same bit layout as collectInput (no nav queue; P2
// keys are gameplay-only).
function collectInputP2() {
  let held = 0;
  for (const m of activeKeysP2.values()) held |= m.held;
  let input = (held | pendingEdgesP2) >>> 0;
  pendingEdgesP2 = 0;
  input = (input | padMask(1)) >>> 0;
  return input;
}

// ---------------------------------------------------------------------------
// Game boot / loop
// ---------------------------------------------------------------------------
let exports = null;
let statePtr = 0, chartsPtr = 0, chartsLen = 0, bandPtr = 0, bandLen = 0;
let imageData = null;
let lastPhase = 0;
let lastPracticeLoops = 0;
let lastPracticeClock = 0;
let lastInfo = 0;
let previewSong = -1;
let loadingSong = -1;
let loadingToken = 0;
let previewToken = 0;
let pausedMs = 0;
let lastGuitarGain = -1, lastBandGain = -1, lastMasterGain = -1;
let autoFrozen = false;
let autoFrozenMs = 0;
// Lose slow-music window (performance.now ms): while set, stems
// decay to a halt over ~2 s on the fail transition instead of
// hard-stopping, and rate application is suspended.
let slowmoUntil = 0;
let lastTime = 0;
let songsMeta = [];
let ready = false;
let savePtr = 0;
let lastSaveAt = 0;
let lastSaveSeq = 0;
const SAVE_KEY = 'gh2-save';

function saveToBrowser() {
  if (!ready || !exports.gh_save_serialize || !savePtr) return false;
  try {
    const len = exports.gh_save_serialize(statePtr, savePtr, exports.gh_save_size()) >>> 0;
    if (!len) return false;
    const bytes = new Uint8Array(exports.memory.buffer, savePtr, len);
    let bin = '';
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    localStorage.setItem(SAVE_KEY, btoa(bin));
    lastSaveAt = performance.now();
    return true;
  } catch (e) { /* storage unavailable (private mode etc.) */ return false; }
}

function loadFromBrowser() {
  if (!exports.gh_save_load || !exports.gh_save_size) return false;
  try {
    const raw = localStorage.getItem(SAVE_KEY);
    if (!raw) return false;
    const bin = atob(raw);
    const p = exports.blood_alloc(Math.max(1, bin.length), 16) >>> 0;
    if (!p) return false;
    const bytes = new Uint8Array(exports.memory.buffer, p, bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const ok = exports.gh_save_load(statePtr, p, bin.length);
    exports.blood_free(p, bin.length);
    return !!ok;
  } catch (e) { /* no/corrupt save: fresh career */ return false; }
}

function readFb() {
  const mem = new Uint8Array(exports.memory.buffer, statePtr, W * H * 4);
  imageData.data.set(mem);
  ctx.putImageData(imageData, 0, 0);
}

// ---- stage workers ----
// The 3D stage is drawn by workers (stage_worker.js) so the main thread only
// draws the highway and HUD. The picture shown is the last one finished; if
// workers are unavailable or late the core draws the stage itself.
const STAGE_WORDS = 21;
const STAGE_WORKERS = 3;
const stage = { workers: [], ready: 0, busy: 0, id: 0, song: -1, parts: [], done: null, inputsPtr: 0, edges: [0, 150, 280, H], ms: [] };
window.__stage = stage; // playtest probe, like window.__gh

function dropStageWorkers(reason) {
  if (reason) console.warn('stage workers off:', reason);
  for (const w of stage.workers) w.terminate();
  stage.workers = [];
  stage.done = null;
}

function startStageWorkers() {
  if (typeof Worker === 'undefined' || (navigator.hardwareConcurrency || 1) < 4) return;
  if (typeof exports.gh_stage_inputs !== 'function') return;
  stage.inputsPtr = exports.blood_alloc(STAGE_WORDS * 4, 16) >>> 0;
  if (!stage.inputsPtr) return;
  for (let band = 0; band < STAGE_WORKERS; band++) {
    const w = new Worker('./stage_worker.js');
    w.onerror = (e) => dropStageWorkers(e.message);
    w.onmessage = ({ data }) => {
      if (data.error) { dropStageWorkers(data.error); return; }
      if (data.ready) { stage.ready++; return; }
      stage.busy--;
      stage.parts[band] = data.ok ? { y0: data.y0, pixels: new Uint8Array(data.pixels) } : null;
      stage.ms[band] = data.ms;
      if (stage.busy > 0) return;
      stage.done = stage.parts.every(Boolean) ? { song: stage.song, parts: stage.parts.slice() } : null;
      balanceStage();
    };
    w.postMessage({ start: true, words: STAGE_WORDS });
    stage.workers.push(w);
  }
}

// Move the row boundaries towards equal drawing time, taking the cost of a
// row as even within each worker's share.
function balanceStage() {
  const { edges, ms } = stage;
  const share = ms.reduce((a, b) => a + b, 0) / STAGE_WORKERS;
  const next = edges.slice();
  for (let k = 1, band = 0, before = 0; k < STAGE_WORKERS; k++) {
    while (band < STAGE_WORKERS - 1 && before + ms[band] < share * k) before += ms[band++];
    const rows = edges[band + 1] - edges[band];
    const ideal = edges[band] + rows * Math.min(1, (share * k - before) / Math.max(ms[band], 0.01));
    next[k] = Math.round(edges[k] + (ideal - edges[k]) * 0.3);
    next[k] = Math.max(next[k - 1] + 24, Math.min(H - 24 * (STAGE_WORKERS - k), next[k]));
  }
  stage.edges = next;
}

// Before a tick: hand the core the newest finished stage picture.
function supplyStage() {
  if (!stage.done || !stage.workers.length) return;
  if (!exports.gh_stage_inputs(statePtr, stage.inputsPtr, STAGE_WORDS)) { stage.done = null; return; }
  if (new Uint32Array(exports.memory.buffer, stage.inputsPtr, STAGE_WORDS)[1] !== stage.done.song) { stage.done = null; return; }
  const fb = new Uint8Array(exports.memory.buffer, statePtr, W * H * 4);
  for (const { y0, pixels } of stage.done.parts) fb.set(pixels, y0 * W * 4);
  exports.gh_stage_supplied(statePtr);
}

// After a tick: ask for the next picture once the last one is finished.
function requestStage() {
  if (!stage.workers.length || stage.ready < stage.workers.length || stage.busy) return;
  if (!exports.gh_stage_inputs(statePtr, stage.inputsPtr, STAGE_WORDS)) return;
  const inputs = new Uint32Array(exports.memory.buffer, stage.inputsPtr, STAGE_WORDS).slice();
  stage.song = inputs[1];
  stage.busy = stage.workers.length;
  stage.id++;
  stage.workers.forEach((w, band) => w.postMessage({ id: stage.id, inputs, y0: stage.edges[band], y1: stage.edges[band + 1] }));
}

async function boot() {
  try {
    statusEl.textContent = 'LOADING GUITAR HERO II…';
    const [wasmRes, uiRes, chartsRes, metaRes, bandRes] = await Promise.all([
      fetch('./gh2.wasm'),
      fetch('./data/ui.bin'),
      fetch('./data/charts.bin'),
      fetch('./data/songs.json'),
      fetch('./data/band.bin'),
    ]);
    if (!wasmRes.ok || !uiRes.ok || !chartsRes.ok || !metaRes.ok || !bandRes.ok) throw new Error('could not fetch game assets');
    const [wasmBytes, uiBytes, chartsOnly, meta, bandBytes] = await Promise.all([
      wasmRes.arrayBuffer(), uiRes.arrayBuffer(), chartsRes.arrayBuffer(), metaRes.json(), bandRes.arrayBuffer(),
    ]);
    // Multiplayer part charts (optional): appended after charts.bin;
    // game.blood locates the GHMU blob after the GHCH section.
    let chartsBytes = chartsOnly;
    try {
      const multiRes = await fetch('./data/multi_charts.bin');
      if (multiRes.ok) {
        const multiBytes = await multiRes.arrayBuffer();
        const both = new Uint8Array(chartsOnly.byteLength + multiBytes.byteLength);
        both.set(new Uint8Array(chartsOnly), 0);
        both.set(new Uint8Array(multiBytes), chartsOnly.byteLength);
        chartsBytes = both.buffer;
      }
    } catch { /* no multi charts: legacy same-chart P2 fallback */ }
    songsMeta = meta.songs || [];
    const { instance } = await WebAssembly.instantiate(wasmBytes, {});
    exports = instance.exports;
    if (exports.__wasm_call_ctors) exports.__wasm_call_ctors();
    const alloc = n => {
      const p = exports.blood_alloc(n, 16) >>> 0;
      if (!p) throw new Error('wasm allocation failed');
      return p;
    };
    const stateSize = exports.gh_size();
    statePtr = alloc(stateSize);
    exports.gh_init(statePtr);
    if (exports.gh_save_size) savePtr = alloc(exports.gh_save_size());
    loadFromBrowser();
    // Playtest opt-out seed: ?unlockall=1 disables career hard lockout
    // for this session (the save's own setting is left untouched... it
    // applies to the live career state only).
    try {
      if (new URLSearchParams(window.location.search).get('unlockall') &&
          typeof exports.gh_set_lockout_off === 'function') {
        exports.gh_set_lockout_off(statePtr, 1);
      }
    } catch (e) { /* ignore */ }
    const uiPtr = alloc(uiBytes.byteLength);
    new Uint8Array(exports.memory.buffer, uiPtr, uiBytes.byteLength).set(new Uint8Array(uiBytes));
    if (!exports.gh_load_ui(statePtr, uiPtr, uiBytes.byteLength)) throw new Error('invalid ui.bin');
    exports.blood_free(uiPtr, uiBytes.byteLength);
    bandPtr = alloc(bandBytes.byteLength);
    bandLen = bandBytes.byteLength;
    new Uint8Array(exports.memory.buffer, bandPtr, bandLen).set(new Uint8Array(bandBytes));
    exports.gh_load_band(statePtr, bandPtr, bandLen);
    chartsPtr = alloc(chartsBytes.byteLength);
    chartsLen = chartsBytes.byteLength;
    new Uint8Array(exports.memory.buffer, chartsPtr, chartsLen).set(new Uint8Array(chartsBytes));
    imageData = ctx.createImageData(W, H);
    ctx.imageSmoothingEnabled = false;
    // draw an initial frame
    lastInfo = (typeof exports.gh_tick_multi === 'function'
      ? exports.gh_tick_multi(statePtr, chartsPtr, chartsLen, 0, 16, 0, 0, 0, 0)
      : exports.gh_tick(statePtr, chartsPtr, chartsLen, 0, 16, 0, 0, 0)) >>> 0;
    lastPhase = lastInfo & 255;
    readFb();
    statusEl.classList.add('hidden');
    ready = true;
    startStageWorkers();
    // Playtest shortcut: ?song=N[&diff=0..3] starts a song directly.
    const params = new URLSearchParams(window.location.search);
    if (params.has('song')) exports.gh_debug_start_song(statePtr, chartsPtr, chartsLen, Number(params.get('song')), Number(params.get('diff') || 3));
    lastTime = performance.now();
    requestAnimationFrame(loop);
  } catch (err) {
    console.error(err);
    statusEl.classList.remove('hidden');
    statusEl.classList.add('error');
    statusEl.textContent = 'Failed to start: ' + (err && err.message ? err.message : String(err));
  }
}

async function handleLoading(songIdx) {
  lastPracticeLoops = 0;
  lastPracticeClock = 0;
  const token = ++loadingToken;
  // Tutorial lessons load their backing stems by gh_stat 136/143
  // (curSong is the virtual chart index 64..72, absent from songsMeta).
  const tutActive = exports && exports.gh_stat(statePtr, 162) === 1;
  const tutSlot = tutActive ? (exports.gh_stat(statePtr, 169) >>> 0) : 0;
  const id = tutActive ? TUT_BACKINGS[tutSlot] : songsMeta[songIdx]?.id;
  loadingSong = songIdx;
  stopSources();
  previewSong = -1;
  previewWanted = false;
  previewToken++;
  if (!id) return;
  try {
    // Practice runs (Blood mode 2) varispeed both stems at
    // practice_speed/100 and loop the section audio; Blood judges on a
    // virtual clock scaled by the same percentage, and re-seeks below
    // when its loop counter changes or the clock jumps back (R restart).
    // Full-duration is still reported to Blood.
    const practice = exports.gh_stat(statePtr, 46) === 2;
    // Load the pitch-correct stretcher module now (async) so it is
    // ready when playback starts; until then varispeed covers.
    if (practice && (exports.gh_stat(statePtr, 149) >>> 0) === 1) ensurePitchWorklets();
    const pStart = exports.gh_stat(statePtr, 96);
    const pEnd = exports.gh_stat(statePtr, 97);
    const pRate = practice ? Math.max(50, Math.min(100, exports.gh_stat(statePtr, 95) >>> 0)) / 100 : 1;
    lastPracticeClock = pStart;
    const res = practice && pEnd > pStart
      ? await startGameAudio(id, pStart, pStart, pEnd, pRate)
      : await startGameAudio(id, 0, undefined, undefined, 1, (ms) => {
        if (token !== loadingToken) return 0;
        exports.gh_audio_ready(statePtr, ms);
        return exports.gh_stat(statePtr, 176) >>> 0;
      });
    if (token !== loadingToken || res.stale) return;
    if (res.ok) {
      // Practice has no intro and is not ready yet; otherwise a no-op.
      exports.gh_audio_ready(statePtr, res.durationMs);
    } else {
      exports.gh_audio_ready(statePtr, 5000);
    }
  } catch (err) {
    console.warn('audio load failed', err);
    if (token === loadingToken) exports.gh_audio_ready(statePtr, 5000);
  }
  if (token === loadingToken) loadingSong = -1;
}

function loop(now) {
  if (!ready) return;
  requestAnimationFrame(loop);
  const dtMs = Math.max(0, Math.min(100, Math.round(now - lastTime)));
  lastTime = now;

  // Determine song time from WebAudio while playing; frozen while paused
  // (manual pause, or auto-freeze while the tab is hidden).
  let timeMs = play.frozenMs;
  if (autoFrozen && lastPhase === 2) {
    timeMs = autoFrozenMs;
  } else if ((lastPhase === 2 || (lastPhase === 5 && play.waiting)) && play.running) {
    // Phase 5 too: the first tick after loading must already be negative, as
    // a clock at 0 skips the intro.
    timeMs = Math.round(currentPlayMs());
  } else if (lastPhase === 3) {
    timeMs = pausedMs;
  }

  const input = collectInput();
  const inputP2 = collectInputP2();
  // Two-player tick when available (P2 mask in the same bit layout);
  // older wasm builds fall back to gh_set_p2_input + gh_tick, then the
  // plain single-player gh_tick.
  const tickStart = performance.now();
  supplyStage();
  let info;
  exports.gh_load_band(statePtr, bandPtr, bandLen);
  if (typeof exports.gh_tick_multi === 'function') {
    info = exports.gh_tick_multi(statePtr, chartsPtr, chartsLen, timeMs >>> 0, dtMs >>> 0, input, inputP2, mouseX | 0, mouseY | 0) >>> 0;
  } else if (typeof exports.gh_set_p2_input === 'function') {
    exports.gh_set_p2_input(statePtr, inputP2);
    info = exports.gh_tick(statePtr, chartsPtr, chartsLen, timeMs >>> 0, dtMs >>> 0, input, mouseX | 0, mouseY | 0) >>> 0;
  } else {
    info = exports.gh_tick(statePtr, chartsPtr, chartsLen, timeMs >>> 0, dtMs >>> 0, input, mouseX | 0, mouseY | 0) >>> 0;
  }
  requestStage();
  stage.tickMs = performance.now() - tickStart;
  const phase = info & 255;
  const curSong = (info >>> 8) & 255;
  const selSong = (info >>> 20) & 255;
  lastInfo = info;
  window.__gh = { info, phase, curSong, selSong, prevPhase: lastPhase, input, timeMs, score: exports.gh_stat(statePtr,0), combo: exports.gh_stat(statePtr,1), health: exports.gh_stat(statePtr,2), hits: exports.gh_stat(statePtr,4), misses: exports.gh_stat(statePtr,5), sp: exports.gh_stat(statePtr,3), bandGain: exports.gh_band_gain(statePtr), fxGain: exports.gh_fx_gain(statePtr), guitarGain: exports.gh_guitar_gain(statePtr), lead: exports.gh_stat(statePtr, 84), sinceHit: exports.gh_stat(statePtr, 85), beatPos: exports.gh_stat(statePtr, 51), whammyPitch: exports.gh_whammy_pitch(statePtr), whammyDeflect: exports.gh_whammy_deflect(statePtr), whammyDriftMs: Math.round(play.whammyDriftMs || 0), sfxPending: exports.gh_audio_sfx_count(statePtr), mode: exports.gh_stat(statePtr, 46), practiceSpeed: exports.gh_stat(statePtr, 95), practiceStart: exports.gh_stat(statePtr, 96), practiceEnd: exports.gh_stat(statePtr, 97), practiceClock: exports.gh_stat(statePtr, 98), practiceLoops: exports.gh_stat(statePtr, 100), metamusic: exports.gh_stat(statePtr, 136), previewSuppressed: exports.gh_stat(statePtr, 137), cash: exports.gh_stat(statePtr, 110), status: exports.gh_stat(statePtr, 111), interKind: exports.gh_stat(statePtr, 115), multiActive: exports.gh_stat(statePtr, 128), multiWinner: exports.gh_stat(statePtr, 129), p2Score: exports.gh_stat(statePtr, 120), p2Combo: exports.gh_stat(statePtr, 121), p2Health: exports.gh_stat(statePtr, 122), p2Sp: exports.gh_stat(statePtr, 123), p2Hits: exports.gh_stat(statePtr, 125), p2Misses: exports.gh_stat(statePtr, 126), p2Whammy: exports.gh_stat(statePtr, 138), p2Diff: exports.gh_stat(statePtr, 139), p2Notes: exports.gh_stat(statePtr, 140), foActive: exports.gh_stat(statePtr, 141), coopMax: exports.gh_stat(statePtr, 142), p1Part: exports.gh_stat(statePtr, 143), p2Part: exports.gh_stat(statePtr, 144), p2Total: exports.gh_stat(statePtr, 145), p2Phrase: exports.gh_stat(statePtr, 146), p1Base: exports.gh_stat(statePtr, 147), p2Base: exports.gh_stat(statePtr, 148), practicePitchCorrect: exports.gh_stat(statePtr, 149), pitchRatioMilli: exports.gh_stat(statePtr, 150), bigNotes: exports.gh_stat(statePtr, 151), stereo: exports.gh_stat(statePtr, 152), bigCursor: exports.gh_stat(statePtr, 153), bigFlash: exports.gh_stat(statePtr, 154), workletMode: play.workletMode, stemMode: play.buffers ? (play.buffers.layers ? 'layers' : 'twostem') : null, stemRoles: Object.keys(play.roleSources), saveReq: exports.gh_stat(statePtr, 155), saveSeq: exports.gh_stat(statePtr, 156), saveResult: exports.gh_stat(statePtr, 157), autosaveOff: exports.gh_stat(statePtr, 158), lockoutOff: exports.gh_stat(statePtr, 159), textMode: exports.gh_stat(statePtr, 160), profileIdx: exports.gh_stat(statePtr, 161), tutActive: exports.gh_stat(statePtr, 162), tutFlat: exports.gh_stat(statePtr, 163), tutPhase: exports.gh_stat(statePtr, 164), tutCount: exports.gh_stat(statePtr, 165), tutTarget: exports.gh_stat(statePtr, 166), tutClock: exports.gh_stat(statePtr, 167), tutHold: exports.gh_stat(statePtr, 168), tutSlot: exports.gh_stat(statePtr, 169), tutDone: exports.gh_stat(statePtr, 170), tutKind: exports.gh_stat(statePtr, 171), tutVoBusy: exports.gh_stat(statePtr, 173), tutStep: exports.gh_stat(statePtr, 172), menuScreen: exports.gh_stat(statePtr, 174), tutDetail: exports.gh_stat(statePtr, 175), inputP2 };

  if (phase === 5) {
    // Loading new song for gameplay (from menu, retry, restart, pause restart).
    if (loadingSong !== curSong) {
      handleLoading(curSong);
    }
    // Keep the loading animation moving while audio decodes.
  } else {
    if (loadingSong !== -1) loadingToken++;
    loadingSong = -1;

    if (phase === 1) {
      // Preview loop for the selected song while browsing the menu.
      // Suppressed while metamusic/a credits stream owns the screen
      // (gh_stat 137; native host mirrors this).
      const suppressPreview = typeof exports.gh_stat === 'function' && exports.gh_stat(statePtr, 137) !== 0;
      if (suppressPreview) {
        if (play.running) stopSources();
        previewSong = -1;
        previewWanted = false;
        previewToken++; // invalidate any in-flight preview decode
      } else if (audioCtx && audioCtx.state === 'running') {
        const meta = songsMeta[selSong];
        if (meta && (previewSong !== selSong || !play.running || !play.loop)) {
          previewSong = selSong;
          const p0 = meta.preview_start || 0;
          let p1 = meta.preview_end || (p0 + 12000);
          if (p1 <= p0) p1 = p0 + 12000;
          startPreview(meta.id, p0, p1);
        }
      } else {
        previewWanted = true;
      }
    } else {
      previewSong = -1;
      previewWanted = false;
      previewToken++;
      if (phase === 0) {
        if (play.running) stopSources();
        play.loop = false;
      } else if (phase === 2) {
        play.loop = false;
        // Tutorial virtual clock (gh_stat 141/142): Blood owns the
        // lesson timeline and holds it during intro VO / trainer /
        // end panels. Stop the stems while held; (re)start them at
        // the Blood clock on release, and resync on >400ms drift.
        let startedAtClock = false;
        if (exports.gh_stat(statePtr, 162) === 1) {
          const tutHold = exports.gh_stat(statePtr, 168) === 1;
          const tutClock = exports.gh_stat(statePtr, 167) >>> 0;
          if (tutHold) {
            if (play.running) stopSources();
          } else if (play.buffers && !play.running) {
            startBuffers(play.buffers, tutClock);
            startedAtClock = true;
          } else if (play.running && Math.abs(currentPlayMs() - tutClock) > 400) {
            startBuffers(play.buffers, tutClock);
            startedAtClock = true;
          }
        }
        // Practice: both stems run varispeed at practice_speed/100
        // (applied per-frame below and at every startBuffers). Blood
        // stops at the range's end (phase 3, the end panel) and restarts
        // the range from there or on R; resync the range audio to the
        // practice clock on each loop increment or backwards clock jump,
        // which also cancels any drift from mid-range speed changes.
        const practMode = exports.gh_stat(statePtr, 46) === 2;
        const practLoops = exports.gh_stat(statePtr, 100);
        const practClock = exports.gh_stat(statePtr, 98) >>> 0;
        const practRate = practMode ? Math.max(50, Math.min(100, exports.gh_stat(statePtr, 95) >>> 0)) / 100 : 1;
        const pS = exports.gh_stat(statePtr, 96), pE = exports.gh_stat(statePtr, 97);
        if (practMode && play.running && play.buffers && pE > pS &&
            (practLoops !== lastPracticeLoops ||
             (lastPracticeClock > 0 && practClock + 50 < lastPracticeClock))) {
          startBuffers(play.buffers, Math.max(pS, Math.min(practClock, pE)), pS, pE, practRate);
        }
        lastPracticeLoops = practLoops;
        lastPracticeClock = practClock;
        if (lastPhase === 3 && !startedAtClock) {
          // Resume after pause (practice keeps its section loop and
          // resumes on Blood's practice clock at the current speed).
          // Skipped when the tutorial block above already restarted
          // the stems at the Blood clock this frame (double start).
          if (play.buffers) {
            if (exports.gh_stat(statePtr, 162) === 1 && exports.gh_stat(statePtr, 168) !== 1) {
              startBuffers(play.buffers, exports.gh_stat(statePtr, 167) >>> 0);
            } else if (practMode && pE > pS) {
              startBuffers(play.buffers, practClock, pS, pE, practRate);
            } else {
              startBuffers(play.buffers, pausedMs);
            }
          }
        } else if (autoFrozen && !document.hidden) {
          // Resume after the tab was hidden: restart the stems at the
          // frozen position so song time and playback stay in sync
          // (practice: section loop + speed + Blood's clock).
          if (play.buffers && !startedAtClock) {
            if (practMode && pE > pS) startBuffers(play.buffers, practClock, pS, pE, practRate);
            else startBuffers(play.buffers, autoFrozenMs);
          }
          autoFrozen = false;
        }
      } else if (phase === 3) {
        if (lastPhase === 2) {
          pausedMs = play.running ? Math.round(currentPlayMs()) : timeMs;
          stopSources();
          play.frozenMs = pausedMs;
          play.loop = false;
          autoFrozen = false;
        }
      } else if (phase === 4) {
        // Results: a queued fail cue (12, drained later this frame)
        // means slow the music to a halt over ~2 s (slow_music);
        // a win/quit stops at once. Expiry stops the decayed stems.
        if (slowmoUntil && now >= slowmoUntil) {
          slowmoUntil = 0;
          lastBandGain = -1; lastGuitarGain = -1; // force bus reapply after a worklet slow fade
          if (play.running) stopSources();
        } else if (!slowmoUntil && lastPhase !== 4 && sfxQueueHas(12)) {
          startSlowStop(now);
        } else if (!slowmoUntil && play.running) {
          stopSources();
        }
        play.loop = false;
      }
    }
  }

  // Apply stem/master gains with smoothing, but only schedule a new
  // automation event when the target actually moved (calling
  // setTargetAtTime every frame piles up redundant events).
  const applyGain = (node, value, tau, last) => {
    if (!node || !audioCtx || Math.abs(value - last) < 0.0005) return last;
    try { node.gain.setTargetAtTime(value, audioCtx.currentTime, tau); } catch { node.gain.value = value; }
    return value;
  };
  // A hit opens the guitar at once; a miss fades it out.
  const wantGuitar = exports.gh_guitar_gain(statePtr) / 100;
  lastGuitarGain = applyGain(guitarGain, wantGuitar, wantGuitar > lastGuitarGain ? 0.003 : 0.015, lastGuitarGain);
  // Options band volume ladder (FUN_0010da08/FUN_0010e3a8), 0 dB default.
  lastBandGain = applyGain(bandGain, exports.gh_band_gain(statePtr) / 10000, 0.02, lastBandGain);
  lastMasterGain = applyGain(masterGain, exports.gh_audio_gain(statePtr) / 10000, 0.02, lastMasterGain);
  lastSfxGain = applyGain(sfxGain, exports.gh_fx_gain(statePtr) / 10000, 0.02, lastSfxGain);
  // Stereo option: mono downmix graph toggle (level via Blood's
  // mono master gain inside gh_audio_gain).
  setMono((exports.gh_stat(statePtr, 152) >>> 0) === 0);

  // Stem playback rates: practice varispeed on BOTH stems plus whammy
  // bend on the guitar stem only (guitar = practiceSpeed x whammy).
  // Practice speed comes from gh_stat 95 (50..100) while a practice run
  // is in phase 2/3, else 1 — so speed changes in play (arrow keys) and
  // in the practice pause menu take effect without restarting the
  // sources, ramped by setTargetAtTime in applyPlaybackRates.
  // gh_whammy_pitch is 1000 (neutral) outside held sustains, including
  // menu preview, so applying both every frame is safe. Song time
  // (currentPlayMs) follows the BAND rate (the chart clock), so the
  // whammy bend cannot skew chart timing. The bend does leave the
  // guitar stem ahead of the band by the integrated bend (up to a
  // few hundred ms on a long sustain); when the bend is neutral we
  // ease that drift back with whammyCorrectionFactor (native host
  // mirrors this in gh_whammy_correction) instead of leaving the
  // guitar permanently shifted against the drums.
  // Pitch-correct worklet hand-over (goal-practicepitch): switches
  // stems between varispeed and stretch as the T toggle / speed /
  // worklet readiness changes; a no-op in every other state.
  if (!slowmoUntil) syncPitchWorkletMode(phase);
  if (!slowmoUntil && audioCtx && play.running && (play.workletMode || play.sources.length)) {
    let practRateNow = 1;
    if (exports.gh_stat(statePtr, 46) === 2 && (phase === 2 || phase === 3)) {
      practRateNow = Math.max(50, Math.min(100, exports.gh_stat(statePtr, 95) >>> 0)) / 100;
    }
    const whammyRatio = (exports.gh_whammy_pitch(statePtr) >>> 0) / 1000 || 1;
    // Correction from the drift accumulated so far, then integrate
    // this frame's drift at the COMMANDED (corrected) rates so the
    // model actually decays under correction (target rates; the
    // 50 ms rate ramp lag vs the 1000 ms Blood bend ramp makes the
    // model error a few ms, and the correction is a feedback loop
    // on this model). Varispeed: guitar source advances at
    // tempo x whammy x corr vs band at tempo. Worklet stretch:
    // guitar source advances at whammy x corr vs band at 1.0.
    const neutral = whammyRatio > 0.9995 && whammyRatio < 1.0005;
    // Worklet stretch re-anchors the guitar read position to the
    // chart every hop, so no drift accumulates there (native slice
    // engine likewise); only the varispeed model integrates.
    if (play.workletMode) play.whammyDriftMs = 0;
    const corr = neutral ? whammyCorrectionFactor(play.whammyDriftMs || 0) : 1;
    const gtrCmd = play.workletMode ? whammyRatio * corr : practRateNow * whammyRatio * corr;
    const bandSrcRate = play.workletMode ? 1 : practRateNow;
    play.whammyDriftMs = Math.max(-1500, Math.min(1500,
      (play.whammyDriftMs || 0) + (gtrCmd - bandSrcRate) * dtMs));
    // Large drift (a long whammy hold): crossfade-resync the guitar
    // source now instead of easing for seconds while early.
    if (neutral && !play.workletMode && Math.abs(play.whammyDriftMs) > 80) {
      resyncGuitarSource();
    }
    applyPlaybackRates(practRateNow, gtrCmd);
  }

  // Play any SFX events the game queued this tick, then drain the queue.
  drainSfx();
  lastPhase = phase;
  readFb();
  // Blood->host save channel (gh_stat 136 kind / 137 sequence / 138
  // result): career events (results, purchases, profile edits) and the
  // Options > Data Settings SAVE/LOAD buttons raise requests here;
  // autosave requests only fire when the in-game autosave toggle is ON.
  if (typeof exports.gh_stat === 'function' && typeof exports.gh_save_ack === 'function') {
    const seq = exports.gh_stat(statePtr, 156) >>> 0;
    if (seq !== lastSaveSeq) {
      lastSaveSeq = seq;
      const kind = exports.gh_stat(statePtr, 155) >>> 0;
      if (kind === 1) exports.gh_save_ack(statePtr, saveToBrowser() ? 1 : 2);
      else if (kind === 2) exports.gh_save_ack(statePtr, loadFromBrowser() ? 1 : 2);
    }
  }
}

// Freeze song playback while the tab is hidden (rAF stops but WebAudio
// would keep playing and desync the chart); the loop resumes the stems
// at autoFrozenMs when the tab becomes visible again.
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    // Honor the in-game autosave toggle (gh_stat 139): with autosave OFF
    // only an explicit Options > Data Settings SAVE persists progress.
    if (!exports || typeof exports.gh_stat !== 'function' || exports.gh_stat(statePtr, 158) === 0) saveToBrowser();
    if (lastPhase === 2 && play.running) {
      autoFrozenMs = Math.round(currentPlayMs());
      autoFrozen = true;
      play.frozenMs = autoFrozenMs;
      stopSources();
    } else if (lastPhase === 1 && play.running) {
      stopSources();
      previewSong = -1;
    }
    // Media pause: suspend the whole context so SFX loops (crowd,
    // metamusic, panel loops) freeze with the tab instead of
    // playing on silently; resumed on visibility return below.
    if (audioCtx && audioCtx.state === 'running') {
      audioCtx.suspend().catch(() => {});
    }
  } else if (audioCtx && audioCtx.state === 'suspended') {
    audioCtx.resume().then(() => {
      audioUnlocked = true;
      if (previewWanted && lastPhase === 1) previewSong = -1;
    }).catch(() => {});
  }
});

// Re-arm preview after the first user gesture unlocks audio.
for (const evName of ['pointerdown', 'keydown']) {
  window.addEventListener(evName, () => {
    ensureAudio();
    if (audioUnlocked && lastPhase === 1) previewSong = -1;
  }, { passive: true });
}

boot();
