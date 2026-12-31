#!/usr/bin/env node
// WASM tutorial smoke harness (goal2-tutorialplus).
//
// Instantiates port/web/gh2.wasm directly in Node (the module has zero
// imports), loads ui.bin/charts.bin exactly like port/web/main.js,
// then drives scripted lessons through gh_tick with a virtual clock
// (dt=16ms; song time follows gh_stat 167 like the hosts' seek logic;
// gh_audio_ready answers phase 5 with a fixed duration). Scenarios:
//   1. gating: tut_2/tut_3 groups locked without progress
//   2. tuning lesson (flat 0): intro skip -> trainer -> done bit
//   3. hammer-on trainer (flat 11, lockout opt-out): 3 sequences
//   4. pull-off demo trainer (flat 13): 3 sequences -> real segment
// Prerequisites: ./build-web.sh has built port/web/gh2.wasm and the
// generated assets exist in port/web/data (ui.bin, charts.bin), e.g.
// via tools/build_assets.sh or a symlink to a built tree.
// Run: node tools/tutorial_smoke.mjs   (exit 0 = pass)
import { readFileSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const WEB = process.env.GH2_WEB_DIR || join(ROOT, 'port', 'web');
const wasmPath = join(WEB, 'gh2.wasm');
const uiPath = join(WEB, 'data', 'ui.bin');
const chartsPath = join(WEB, 'data', 'charts.bin');
for (const p of [wasmPath, uiPath, chartsPath]) {
  if (!existsSync(p)) {
    console.error(`tutorial_smoke: missing ${p}`);
    console.error('build first: (cd port && ./build-web.sh) and generate assets (tools/build_assets.sh), or set GH2_WEB_DIR');
    process.exit(1);
  }
}
const wasmBytes = readFileSync(wasmPath);
const uiBytes = readFileSync(uiPath);
const chartsBytes = readFileSync(chartsPath);

// Input bits (mirror native host.c / gh.ui_flow).
const IN_ENTER = 1 << 14;
const IN_DOWN = 1 << 17;
const fretMask = (lane, strum = false) =>
  (1 << lane) | (1 << (lane + 8)) | (strum ? (1 << 13) : 0);

// gh_stat registers used here (see HANDOVER gh_stat map).
const S_ACTIVE = 162, S_FLAT = 163, S_PHASE = 164, S_COUNT = 165, S_TARGET = 166;
const S_CLOCK = 167, S_DONE = 170, S_STEP = 172, S_MENU = 174, S_TUTDETAIL = 175;
const SCREEN_MAIN = 0, SCREEN_TRAINING = 9;
// gh.ui_tutorial phases.
const PH_INTRO = 0, PH_ACTIVE = 1, PH_TRAINER = 2, PH_DONE = 3, PH_PANEL = 4, PH_RETRY = 5;

async function makeState() {
  const { instance } = await WebAssembly.instantiate(wasmBytes, {});
  const ex = instance.exports;
  if (ex.__wasm_call_ctors) ex.__wasm_call_ctors();
  const alloc = (n) => {
    const p = ex.blood_alloc(n, 16) >>> 0;
    if (!p) throw new Error('wasm allocation failed');
    return p;
  };
  const state = alloc(ex.gh_size());
  ex.gh_init(state);
  const uiPtr = alloc(uiBytes.byteLength);
  new Uint8Array(ex.memory.buffer, uiPtr, uiBytes.byteLength).set(uiBytes);
  if (!ex.gh_load_ui(state, uiPtr, uiBytes.byteLength)) throw new Error('gh_load_ui failed');
  ex.blood_free(uiPtr, uiBytes.byteLength);
  const chartsPtr = alloc(chartsBytes.byteLength);
  new Uint8Array(ex.memory.buffer, chartsPtr, chartsBytes.byteLength).set(chartsBytes);
  return { ex, state, chartsPtr, chartsLen: chartsBytes.byteLength, lastPhase: -1, frame: 0 };
}

function stat(S, n) { return S.ex.gh_stat(S.state, n) >>> 0; }

function tick(S, input = 0) {
  const timeMs = stat(S, S_CLOCK);
  const info = (typeof S.ex.gh_tick_multi === 'function'
    ? S.ex.gh_tick_multi(S.state, S.chartsPtr, S.chartsLen, timeMs, 16, input, 0, 0, 0)
    : S.ex.gh_tick(S.state, S.chartsPtr, S.chartsLen, timeMs, 16, input, 0, 0)) >>> 0;
  S.frame++;
  const phase = info & 255;
  if (phase === 5 && S.lastPhase !== 5) S.ex.gh_audio_ready(S.state, 240000);
  S.lastPhase = phase;
  return info;
}

function press(S, mask, holdFrames = 1, gapFrames = 8) {
  for (let i = 0; i < holdFrames; i++) tick(S, mask);
  for (let i = 0; i < gapFrames; i++) tick(S, 0);
}

function waitFor(S, pred, label, maxFrames = 6000) {
  for (let i = 0; i < maxFrames; i++) {
    tick(S, 0);
    if (pred()) return;
  }
  throw new Error(`timeout waiting for ${label} (frame=${S.frame} active=${stat(S, S_ACTIVE)} flat=${stat(S, S_FLAT)} tutPhase=${stat(S, S_PHASE)} menu=${stat(S, S_MENU)} detail=${stat(S, S_TUTDETAIL)})`);
}

// Splash -> main menu (RETURN advances), then DOWN x2 to TRAINING.
async function toTrainingGroups(S) {
  // Title (phase 0) -> main menu: ENTER leaves the title (menu_screen
  // already reads SCREEN_MAIN there, so gate on the tick phase too).
  press(S, IN_ENTER, 1, 20);
  waitFor(S, () => S.lastPhase === 1 && stat(S, S_MENU) === SCREEN_MAIN, 'main menu');
  press(S, IN_DOWN, 1, 10);
  press(S, IN_DOWN, 1, 10);
  press(S, IN_ENTER, 1, 10);
  waitFor(S, () => stat(S, S_MENU) === SCREEN_TRAINING && stat(S, S_TUTDETAIL) === 0, 'training groups');
}

// From the groups list: open group `downs` DOWNs deep, lesson `lessonDowns` deep, start it.
async function startLesson(S, groupDowns, lessonDowns, flat) {
  for (let i = 0; i < groupDowns; i++) press(S, IN_DOWN, 1, 10);
  press(S, IN_ENTER, 1, 10);
  waitFor(S, () => stat(S, S_TUTDETAIL) === 1, 'lesson list');
  for (let i = 0; i < lessonDowns; i++) press(S, IN_DOWN, 1, 10);
  press(S, IN_ENTER, 1, 10);
  waitFor(S, () => stat(S, S_TUTDETAIL) === 2, 'lesson detail');
  press(S, IN_ENTER, 1, 10);
  waitFor(S, () => stat(S, S_ACTIVE) === 1 && stat(S, S_FLAT) === flat, `lesson flat ${flat} started`);
}

// ENTER skips each intro VO line; poll until the phase flips.
function skipIntroTo(S, wantPhase, label) {
  for (let i = 0; i < 6000; i++) {
    tick(S, i % 6 === 0 ? IN_ENTER : 0);
    if (stat(S, S_PHASE) === wantPhase) return;
    if (stat(S, S_PHASE) === PH_RETRY) throw new Error(`${label}: hit RETRY during intro`);
  }
  throw new Error(`timeout skipping intro to ${label} (phase=${stat(S, S_PHASE)} step=${stat(S, S_STEP)})`);
}

async function scenarioGating() {
  const S = await makeState();
  await toTrainingGroups(S);
  // tut_2 locked: DOWN to Star Power group, RETURN must not open it.
  press(S, IN_DOWN, 1, 12);
  press(S, IN_ENTER, 1, 12);
  assert.equal(stat(S, S_TUTDETAIL), 0, 'locked tut_2 group opened');
  assert.equal(stat(S, S_ACTIVE), 0, 'locked group started a lesson');
  // tut_3 locked likewise.
  press(S, IN_DOWN, 1, 12);
  press(S, IN_ENTER, 1, 12);
  assert.equal(stat(S, S_TUTDETAIL), 0, 'locked tut_3 group opened');
  console.log('ok gating: tut_2/tut_3 locked without progress');
}

async function scenarioTuning() {
  const S = await makeState();
  await toTrainingGroups(S);
  await startLesson(S, 0, 0, 0);
  skipIntroTo(S, PH_TRAINER, 'tuning trainer');
  // Each fret x3: fret held + strum edge.
  outer: for (let rep = 0; rep < 3; rep++) {
    for (let lane = 0; lane < 5; lane++) {
      press(S, fretMask(lane, true), 1, 6);
      if (stat(S, S_PHASE) === PH_DONE) break outer;
    }
  }
  assert.equal(stat(S, S_PHASE), PH_DONE, 'tuning did not complete after 3x each fret');
  waitFor(S, () => stat(S, S_PHASE) === PH_PANEL, 'tuning panel');
  assert.ok(stat(S, S_DONE) & 1, `tuning done bit not set (mask=${stat(S, S_DONE)})`);
  console.log(`ok tuning: lesson complete (done mask ${stat(S, S_DONE)}, frame ${S.frame})`);
}

async function scenarioHopoTrainer() {
  const S = await makeState();
  S.ex.gh_set_lockout_off(S.state, 1);
  await toTrainingGroups(S);
  await startLesson(S, 2, 1, 11);
  skipIntroTo(S, PH_TRAINER, 'hopo trainer');
  const count0 = stat(S, S_COUNT);
  for (let seq = 0; seq < 3; seq++) {
    press(S, fretMask(0, true), 1, 6); // strum + green highest
    press(S, fretMask(1), 1, 6);       // hammer red (no strum)
    press(S, fretMask(2), 1, 6);       // hammer yellow (no strum)
  }
  assert.equal(stat(S, S_PHASE), PH_DONE, 'hopo trainer did not complete after 3 sequences');
  assert.ok(stat(S, S_COUNT) >= 3, `hopo count ${stat(S, S_COUNT)} < 3 (was ${count0})`);
  waitFor(S, () => stat(S, S_PHASE) === PH_PANEL, 'hopo panel');
  assert.ok(stat(S, S_DONE) & (1 << 11), `hopo done bit not set (mask=${stat(S, S_DONE)})`);
  console.log(`ok hopo trainer: 3 sequences complete (done mask ${stat(S, S_DONE)}, frame ${S.frame})`);
}

async function scenarioPulloff() {
  const S = await makeState();
  S.ex.gh_set_lockout_off(S.state, 1);
  await toTrainingGroups(S);
  await startLesson(S, 2, 3, 13);
  skipIntroTo(S, PH_TRAINER, 'pulloff demo trainer');
  for (let seq = 0; seq < 3; seq++) {
    press(S, fretMask(2, true), 1, 6); // strum + yellow highest
    press(S, fretMask(1), 1, 6);       // let go to red highest
    press(S, fretMask(0), 1, 6);       // let go to green highest
  }
  // Demo done -> seg2 real intro (target reset to 8), then ACTIVE.
  waitFor(S, () => stat(S, S_TARGET) === 8, 'pulloff real segment target');
  assert.equal(stat(S, S_PHASE), PH_INTRO, `pulloff seg2 phase=${stat(S, S_PHASE)}`);
  skipIntroTo(S, PH_ACTIVE, 'pulloff real active');
  assert.notEqual(stat(S, S_PHASE), PH_RETRY);
  console.log(`ok pulloff: demo sequences -> real segment active (frame ${S.frame})`);
}

await scenarioGating();
await scenarioTuning();
await scenarioHopoTrainer();
await scenarioPulloff();
console.log('tutorial_smoke: all scenarios passed');
