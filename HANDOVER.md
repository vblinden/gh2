# Guitar Hero II Blood port — handover

_Updated 2026-12-30; work happens on `master`. Remote: `origin` (`git@github.com:vblinden/gh2.git`)._

## Playtest build right now

The playable web build is in `port/web/` (all assets regenerated on this Mac from the full ISO):

```bash
cd gh2
python3 -m http.server 8090 --bind 0.0.0.0 --directory port/web
# open http://127.0.0.1:8090/
```

Native macOS binary: `port/gh2-native` (run from `port/` so it finds `assets/` and `web/data/`).

Controls:
- **Menus:** arrows navigate, Enter/A continue, S/Esc/Backspace back, mouse click rows/buttons; text entry accepts keyboard typing + onscreen 39-cell keyboard; Tab is career/bonus in setlists and P2 hand-off in 2P select.
- **Gameplay:** `A S D F G` frets; `Space`/`Shift` strum (P1; `J` is P2 fret 3); `X` star power; hold `↓` on a sustain = whammy pitch bend; `Esc` pause; `R` restart; `P` practice setup.
- **Career:** per-difficulty venue/song progression from `campaign.dtb`; lockout opt-out in Options > Data Settings or `GH2_UNLOCK_ALL=1` / `?unlockall=1`; HUB → HERO / GUITAR / STORE with 8 profile slots, free-text names/initials, character/outfit/skin/guitar selects, baked guitar thumbnails, per-difficulty beaten/stars/best (save v4, 2335 B in 4096-byte cap, loads v1/old v2/v3); real save/load (native `gh2_save.bin`, web localStorage `gh2-save`), autosave toggle, boot profile chooser, exact DTB lag calibration.
- **Practice:** setup song/difficulty/start and end section (decoded MIDI `[section]` markers)/speed/pitch; in-run `←/→` speed, `T` toggles pitch-preserving time-stretch vs varispeed, `R` restarts the range, `Esc` practice pause; native slice engine + web AudioWorklet (varispeed fallback).
- **Training/Tutorials:** all 14 lessons playable end to end (decoded scripts, exact hammer-on/pull-off trainer sequences, wail 0.01-rate deploy, group gating from tutorials.dtb, intro/feedback VO banks, 9 backing stems, bkgd_music+bkgd_hum, highlight frames, lefty mirrors, done stings, progress save).
- **Multiplayer (local 2P):** P2 keyboard `U I O J K`, `/` strum, `.` SP, `,` whammy or Digit1–5/Digit6; gamepads map 1/2 (A/B/X/Y/LB frets, RB strum, START SP, LT whammy, d-pad, BACK pause). Per-player chart/guitar/character/difficulty select. Co-op: P1 lead/co-op-lead, P2 bass/rhythm per `songs.dtb`; exact co-op stars (4★=2×Medium max, 5★=2×Expert max); shared score/meter/SP (both tilt). Face-Off: authored pitch base+9/base+10 VS markers split per difficulty; unison/carry-forward documented; independent judging/HUD/winner; Pro Face-Off disables SP. Either player can pause; results CONTINUE returns to multiplayer shell. **View:** two 3D tracks (`draw_split_tracks` in `game.blood`: the single-player camera squeezed into each half, track scaled 0.76, `track_graphics.dtb` `use_dual_perspective`) sharing every highway draw function through `TrackPane`; meters from `hud_vs`/`lead_meter` and the `coop_*` milos (`multi_hud.blood`, geometry baked as consts by `tools/build_multi_hud.py`, so no `ui.bin` or `Game` space). Slide-in, streak shake, star power kick, lamps, needles and STAR POWER READY follow the authored animations. Capture with `tools/capture.sh -M vs|fo|coop` (`-y` player 2 star power, `-n` player 2 misses); time with `tools/web_perf.mjs --multi vs|fo|coop`.
- **Options:** audio Band/Guitar/SFX + stereo, video lefty/widescreen/pscan + lag calibration, language word-art locale (eng/fre/ita/deu/esl; text stays English), data/manage band/autosave/lockout, real memory-card save/load, bonus, credits (credits stream + metamusic stop). Boot publisher logos (Activision/Harmonix/RedOctane) precede title; 60 s idle enters attract/faketrack overlay.

## Current status

Coverage (`python3 tools/port_status.py`):

```json
{"total_functions": 11489, "translated_referenced": 11489, "remaining": 0, "percent": 100.0}
```

Depth audit (`python3 tools/translation_audit.py`, static heuristic triage — **not proof of behavioral equivalence**):

- Total decompiled functions: **11,489**
- Dedicated implementation addresses: **11,489**
- No-standalone addresses: **0**
- **FULL: 11,489**
- **MODELED: 0**
- **STUB: 0**
- Blood functions parsed: **14,368**; active gameplay path: 131 addresses — all 131 FULL

Tests / build:

- **3,979 Blood tests pass** (`blood test`, uncached), plus 380 mouse checks: `python3 native/test_menu_mouse.py` from `port/` clicks the menu items where they are drawn (its coordinates are written in, so moving a control means updating it).
- Compared with PS2 footage: stage lighting, highway effects, HUD and menus. Notes of 160 ticks or less have no sustain, as in the original MIDI parser. Stage lamps, fire and sparks come from the `<venue>_lighting` scenes (`tools/lamp_scene.py`, `lamps.blood`); screens, tickers, flames and props play the venues' own MatAnim/TransAnim per excitement level (`tools/venue_anim.py`, `venue_anim.blood`, generated `anim_meta.blood`). No authored swing was found for the hanging lamps. After `build_visual_assets.py` always run `build_char_art.py`. `port/native/capture_menu.c` photographs the menus.
- `./tools/verify_port.sh` passes — `blood check`, tests, web WASM, native macOS build.
- `port/assets/ui.bin` = **51,184,464 B (~48.8 MiB)**:
  - prefix (fonts/logos/status/posters/photos/surfaces/pictures) 4,496,916
  - `milo_art` 34,183,808 B — **1,041 unique textures, 550 aliases** (base + world + localized + `xlocz_` 198-art sweep + `xloczz_` 53-art sweep + 45 baked `zgtr_` guitar thumbnails); menu art the port draws by a literal id keeps its disc size, up to 512 px (`SHOWN_CAP` in `build_milo_art.py`)
  - `font_art` 1,884,672 B — **19 faces, 2,103 glyphs, 3,738 kern pairs**
  - `mesh_art` 3,791,556 B v2 — **39 scenes** (track, UI/HUD, all 8 venues and their lamps), 2,862 nodes, 1,917 mesh instances, 1,204 geometries, 91,755 verts, 237,336 indices, plus 118 authored venue anim track sets + 51 ParticleSys emitters
  - `char_art` 6,827,512 B — **40 skinned rigs** (all 19 guitarist outfits without a guitar, bass, drummer, the venue drum kits, crowd models), 1,648 bones, 1,374 meshes, 104,082 verts, 388,824 indices, 141 textures, 61 clips
- `band.bin` 5,884,928 B (`tools/build_band.py`) — the band art that changes per song: 3 front people (metal singer, female singer, keyboardist) with their clips, 63 guitars, 64 lip-sync tracks, each its own small pack. Hosts keep the file in memory and call `gh_load_band` before every tick; `gh.band` copies the current song's entries into `Game` (`front_art` 294,912 B, `guitar_art` 131,072 B, `lips` 16,384 B), so more guitars or singers cost no `Game` room.
- `Game` (`gh_size`) = **60,849,816 B (~58 MiB)**; exact-size assertions in `visuals.blood`/`milo_art.blood`/`mesh_art.blood`/`font_art.blood`/`char_art.blood`, ceiling 64 MiB (a budget, not a platform limit; 62 MB was checked on web and native).
- Generated assets (`port/assets/`, `port/web/data/`, `port/web/gh2.wasm`, `port/gh2-native`, `port/native/libgh2.*`, `expanded/`, `disc/`, `tmp/`) are gitignored and must not be committed.
- Runtime audio: 128 song OGG stems (+ optional 4-layer drums/guitar/bass/rhythm decode), **547 SFX/crowd/metamusic/encore/tutorial OGGs (~50 MB)** in `port/web/data/sfx/`.
- Data: `charts.bin` 3.5 MB (64 songs + trailing big-note/section blocks + 9 tutorial charts), `multi_charts.bin` ~10.6 MB (lead/co-op lead/rhythm/bass + exact Face-Off splits/marker segments).

## `gh_stat` host-contract map (collision-free)

- `0..118`: score/combo/health/SP/feedback/practice/audio/career basics (see `game.blood` `gh_stat`).
- `120..135`: multiplayer P2 registers (score/combo/health/sp/timer/hits/misses/max combo/active/winner/sp phrases/feedback kind/matcher hits/watcher hits/combined score/failed).
- `136..137`: audio — 136 metamusic wanted, 137 song-preview suppression.
- `138..148`: multiplayer part data — 138 p2 whammy permille, 139 p2 difficulty, 140 p2 note count, 141 Face-Off active/waiting player, 142 co-op expert threshold/max, 143 P1 part, 144 P2 part, 145 p2 total notes, 146 p2 phrase count, 147 P1 base score, 148 P2 base score.
- `149..154`: practice/big notes — 149 pitch-correct toggle, 150 pitch ratio milli, 151 big-note count, 152 stereo, 153 big-note cursor, 154 big-note flash.
- `155..161`: career/save — 155 save_req kind, 156 sequence, 157 result, 158 autosave_off, 159 lockout_off, 160 text_mode, 161 profile_idx.
- `162..173`: tutorial — 162 active, 163 flat lesson, 164 phase, 165 count, 166 target, 167 clock ms, 168 clock held, 169 backing slot, 170 done bitmask, 171 kind, 172 intro step, 173 VO busy.
- `174..175`: tutorialplus harness — 174 menu_screen, 175 tut_detail. (next free ID: 176.)

## Major systems (all merged)

### Assets / decoding
- `.milo_ps2`: PS2 BinStream header + DEFLATE chunks; decoded Tex rev10 (4/8 bpp paletted), Font rev15, Mat rev27, Mesh rev28 (strips/skinning palettes/offset matrices), Group/Cam/CamShot rev12 (full property stream + embedded poses/FOV), BandLabel/BandButton, Text rev17, TransAnim rev6, MatAnim rev7, AnimFilter rev1, UIList rev2, ParticleSys rev27 (216/216 parse exactly), ParticleSysAnim rev3 (97/97), CharClipSamples rev10 (CharClip/CharBonesSamples/Trans pivots/CharBone). Tools: `milo_ps2.py`, `milo_ps2_decomp.py`, `milo_scene.py`, `milo_anim.py`, `milo_font.py`, `milo_char.py`; docs under `docs/`.
- Builders:
  - `build_visual_assets.py`: UI assets + `build_milo_art.py` (969 textures, xlocz/xloczz/zgtr sweeps) + `build_font_art.py` (19 faces) + `build_mesh_art.py` (31 scenes v2 incl. venue animation/particles) + `build_char_art.py` (23 rigs + 61 clips) + `build_band.py` (band.bin).
  - `build_data.py` (charts + big-note/section trailing blocks), `build_multi_data.py` (per-part + exact Face-Off marker splits/segments + `multi_meta.blood`), `build_tutorial_data.py` (9 tutorial charts appended + tutorial VO/backing metadata/voice ids; preserves big-note/section blocks), `build_trackfx.py` (20 decoded track ParticleSys, 18 panims, 25 explode/splinter families, rail/tail data → `trackfx_meta.blood`), `build_venue_shots.py` (106 CamShot wide shots → `venue_shots_meta.blood`), `build_audio.py` (`--layers` 4-stem decode with exact joint scale), `build_sfx_assets.py` (547 OGGs + `sfx_meta.blood` + manifest; venue bank reaction sequences, metaloop table, crowd Peak/reaction, big-note/fail cues, tutorial hum).
  - `build_art_meta.py`, `build_ui_layout.py`.

### Visuals / 3D / animation
- Software rasterizer + scene renderer: textured meshes, clipping, z-buffer, blend/mask modes, vertex colour, exact UI-ortho painter path, 3D track/venue/char pipelines.
- **All 8 venues 3D** (battle/small1/small2/big/theatre/fest/arena/stone): drawn live every frame by `stage_world.blood` (all 292 authored camera shots, intro/win/lose scenes, crowds, beat-driven lighting; see `docs/stage_format.md`), in row bands on several threads (native tasks, web `stage_worker.js`); 118 authored TransAnim/MatAnim venue mesh tracks + 51 decoded particle emitters; `mesh_art` v2. Band per song (`band`, `quickplay` guitar in songs.dtb): female singer or keyboardist in the singer's place, career songs show the equipped guitar and finish, multiplayer shows player 1's; the singer's jaw follows the song's `.voc` file; hands (`CharIKHand`), arm twists and hair (`CharHair`, `hair.blood`, 60 steps/s) are translated from the original solvers. 3D skinned band/crowd: baked CharClip rigs with layering base→strum→fret, beat-synced clips, normal shading over cached stages, crowd reaction clips; hub offscreen 3D preview; status-art/procedural fallbacks.
- **Track FX:** decoded ParticleSys/ParticleSysAnim pools for smash/star/bonus/miss/overstrum/whammy/sustain burn; 20 `track_explode*` + 5 splinter meshes through `track_explode.filt`/camera on fail with sawdust/smoke pools; extend camera dolly + reveal/pop/timing; side-rail warning/star tints; surface-flash milestone envelopes; per-lane tail material tints; exact MatAnim/TransAnim envelopes (flame/combo lightning/gem sparkle/star meter/amp glow/sparkle/lightning, etc); SP kick + star/big lightning.
- **UI/HUD:** original UI ortho mesh scene renderer + decoded Text/BandLabel/Button records with 19 fonts (rotated/XY draw, flip blit); HUD scene meshes (crowd gauge/needle/zones/ROCK word, star tube/fill, score odometer, streak pips/basket) with mask-solid path; helpbar box meshes; button template pulse; loading rotated word; setlist scroll/tween; venue carousel; endgame receipt reveal/newspaper; career hub preview; boot splash logos; attract/faketrack overlay; language word-art switching; coop HUD sheets; leftover `xloczz_` backdrops wired (options/store/multi/practice/tutorial/highscore).

### Audio
- Native 16-voice mixer + web graph; 4-layer playback (drums/guitar/bass/rhythm, role gain/pitch law, 2-stem fallback `GH2_LAYERS=0`); cubic resampling; loop fades/crossfades/windows; per-event pan; stereo/mono master; preview→preview 1 s crossfade; practice pitch-correct stretch (native slice + web AudioWorklet, exponential/linear envelope, T toggle); whammy +2 semitones on guitar layer; crowd states incl. Peak, pan law, decoded venue bank reactions (`crowd_upto/dnto`), intro+delay+reactions; metamusic 9-loop rotation; encore intro/outro; credits/bkgd_music+bkgd_hum/postshow/wingame/lesson backing; per-venue big-note/fail cue variants; 125 tutorial VO streams; synth/sound/modes tables recorded in `sfx_meta`.

### Gameplay / features
- Career/economy/store/save v4/v3-v1 migrations, reward-guitar lock/unlock via guitars.dtb, per-difficulty progress arrays, free-text names/onsecreen keyboard, profiles/boot chooser, HUB HERO/GUITAR/STORE, guitar renders, DTB lag calibration, memory-card channel (`gh_save_ack`), high-score text, win-game/encore flow.
- Practice (MIDI sections, speed, pitch stretch, big notes at pitch 110, crowd muted, start/end section range, end-of-practice panel).
- Tutorials: 14 lessons, exact trainer algorithms, gating, VO queue, progress, lefty, highlights, wrapup stings.
- Multiplayer: per-part charts, exact co-op star thresholds, Face-Off marker split, either-player pause, P2 input keys + pads, 2P flow.
- Decomp: all 11,489 addresses converted to FULL classification (0 MODELED/STUB), standalone gaps filled; `goal2_missing.blood` adds treemap/hashtable functions; audit tool manual maps emptied.

## Goal-3 in-game visuals + gameplay audio pass

- **HUD (`g3-hud`):** HUD scene meshes now preserve authored 640x480 aspect/bounds (crowd 216x122, star 212x80, score 224x46, streak 238x141); score digits use real slot mapping and are black (the digit texels are), streak lamps count to ten per colour (gold, green, purple; `FUN_002946b0`), the multiplier window is blank at x1 and glows in the streak colour, star tube has left-anchored fill/edge disc/glow + in-scene lightning quads, single clamped ROCK word, soft additive lamps, arc streak pips; 2D backing rects/labels/ticks removed on mesh path.
- **Highway (`g3-highway`):** calibrated authored `track.cam` ground-plane camera (nowbar y483/horizon y256); surface/rails/lane-lines depth-tested so frets sit on the neck; authored `smasher_off` dark spades + per-lane pressed/glow/rim states; gem/star/miss meshes with star spin/SP glow; authored tail profiles; neck motion (milestone track shake, SP kick/zoom, extend dolly).
- **Star Power (`g3-starpower`):** 3D `lightning_1/2` side bolts + cadence, deploy arcs at receptors, ignition/rail flare, world-only deploy zoom, rotating star-gem swirl halo, 4-slot starfire.
- **Venue (`g3-venue`):** bilinear + two-light Lambert venue shading, per-venue exposure/saturation LUT + highway underlay darkening, anchored CamShot director (30% blend/clamped eye/FOV), restrained smoke/light beams/particles, brighter outdoor skies, theatre statue cleanup.
- **Characters (`g3-char`):** removed crowd opaque eye/head shell, added missed bass-guitar parent bone closure, corrected front-left key light/rim/ambient (milo→r3d shade), band placed at horizon (feet y~126) ~110px readable, 4 crowd figures in highway wedges, clap pose mid-health, director-camera unproject placement, guitarist textures 128px.
- **Audio events (`g3-audioevents`):** star-mode clap sequence 309–356 on 500ms beat grid, phrase-complete `sp_awarded1..4` (31–34), rotating `sp_gemhit1..4` (35–38), meter slide 39 at 1.8s, venue crowd-win 232–239, fail crowd-dnto layer, practice whammy/SP lock, pause crowd loop, P2 shared multiplier, duplicate hum branches removed.
- **Audio mixer (`g3-audiomixer`):** layer decode normalized to time-aligned sum peak with headroom, native soft clip above 0.85 FS + web limiter, whammy drift ease/resync, 48kHz device rate scaling, voice stealing/loop retargets, cubic worklet/loop crossfade, 2s lose slow-motion stop, host mirrors for all new IDs (gemhit boosted 0.25→0.45 documented), 640-file native SFX cache.
- **Goal-3 remaining notes:** compose sees score placeholders as white digit tiles at score 0 in very first frames (g3-hud verified 102/404/1069 values; check zero-state digit textures/initial blank mask next); star tube glass still flat-painter translucent at 0 energy; venue report notes miss-smoke particle column in some captures; highway gem top domes bright/white and neck bob is port-added 500ms grid (not tempo-map synced); hub preview not separately screenshot-verified after g3-char; char crowd ears slightly protrude/mannequin-stiff in stills; audioevents slow-music practice-end fade not rendered, encore_yes/no/vroom absent in data; subjective listening still advised.

## Known gaps / remaining polish (honest list)

1. **Decomp caveat:** FULL is heuristic static classification (no supplied-result/vcall/counter/model-doc signals), not formal equivalence proof. Some kernel/RPC/FIFO/hardware boundary outcomes remain caller-passed state under non-detector names (documented in translated_12); legacy non-owner helper names (`*_vcall`, `note_*_legacy`) remain but own no addresses. Many functions use concrete test-visible state/trace fields rather than real PS2 memory/engine internals where those subsystems aren't represented.
2. **Character/venue animation gaps:** characters have no transition graphs (ping-pong clips), look-ats, blinking or eyebrows (lip-sync moves the jaw only); the venue drum kits are matched to venues by file name; character skins (0..3) only change the 2D photo; menus keep 2D status performers; camera-ray placement approximates stage-floor contact. Venue ParticleSysAnim, MeshAnim, EnvAnim, LightAnim, UV rotation, trigger delays, note-hit animations and the encore/win stage effects are not played; small props are dropped to stay inside the `Game` size ceiling; some dynamic venue meshes keep procedural motion, emitter motion is port-shaped from decoded kind/pos/tex, track rate assumed 30 fps.
3. **Track/UI gaps:** particle update order/units inferred, particle spin not rendered, c-block pair semantics beyond pool cap, tail core texture falls back to `track_tail2` (per-lane tints exact; `gem_star.tex` not in milo_art), in two-player games the winner banner over the track (`youwin.mesh`) is not drawn, player 2's strum does not nod the camera, and how long the co-op lamp of the player who broke the streak stays red (1 s) is a guess; HUD `meter_fire` is not drawn; venue carousel list over flat meshes; career/difficulty/setlist/endgame info panels port-drawn.
4. **Feature gaps:** bonus-video rows explain availability but no movie data exists on disc; memcard is a port panel (real file/localStorage behind it) with per-diff counts; cash/status remain single-tour fields while beaten/stars/best are per-difficulty (v4→v3→v4 loses other tours); 2P select has no guitar finish and no co-op part swap; PRO FACE-OFF is always open instead of unlocked; practice lists sections as "Section n" (charts.bin has no names), drops sections without notes where the original greys them, and has no section preview or 1 s end fade; the non-Free Bird encore text and the GUITAR GOD rule are the port's own; controller hardware gate not enforced; no online play; boot-logo durations/attract overlay are port-chosen approximations; language changes word art only (UI text stays English); bonus `ready_gw` packed but unused; attract faketrack has no 3D nocam scene/song playback; tutorial highlight timelines approximated (700 ms cycling + pulse), wrapup holds compressed, diff-note/swing/interface timing approximations.
5. **Audio gaps:** synth.dtb FX cores recorded but not rendered (feedback −96 dB/IOP-side, judged inert); venue `encore_yes/no`/`vroom` decoded but unwired; `tutorial10x/20x` backing tracks decoded but unplayed (lesson backing uses tutorial102/202/205 etc.); crowd pan clamp is an evidence-based assumption; subjective listen test (layer balance, crossfade, Peak/bignote levels, stretch) recommended on main. (g3-audioevents: `claps` and `crowd_win` are now wired on the Blood side — see the g3 host-mirror notes below; they stay silent until both hosts add the listed IDs.)
6. **Asset caveat:** `font_meta.blood` `ASCENT` drifts on macOS vs committed Linux values — after running `build_ui_assets.py`/`build_visual_assets.py` on Mac, `git checkout -- port/src/font_meta.blood` before committing unless intentionally updating. Committed generated metadata: `*_meta.blood` (incl. `char_art_meta.blood`, `trackfx_meta.blood`, `venue_shots_meta.blood`, `tutorial_meta.blood`, `multi_meta.blood`, `ui_layout_meta.blood`), host VO tables, `docs/tutorial_lesson_map.md`. Audit files refreshed on master after merges.

## g3-audioevents (branch `g3-audioevents`): Blood-side gameplay audio audit

Gameplay audio events audited against `ui/gen/game.dtb` +
`config/gen/sfx_macros.dtb` (decoded via `tools/dtb.py`): star-ready/
deploy/end, phrase awarded, gem hits, streak breaks, big notes, claps,
crowd reactions, pause/resume (all panels), fail/win. Blood fixes in
`port/src/{audio_events,game,ui_practice,ui_tutorial,state}.blood`
(no `Game` size change — two spare pad bytes repurposed). `blood test`
now 3,911 pass.

**REQUIRED host mirror (native `port/native/main.c` + web
`port/web/main.js` — silenced until added):**

- Fixed one-shots: `31 sp_awarded1 0.79`, `32 sp_awarded2 0.79`,
  `33 sp_awarded3 0.79`, `34 sp_awarded4 0.79`, `35 sp_gemhit1 0.25`,
  `36 sp_gemhit2 0.25`, `37 sp_gemhit3 0.25`, `38 sp_gemhit4 0.25`,
  `39 meter_slide 0.80` (all pan 0, not loops).
- Dynamic crowd-win one-shots `232+venue`: names
  `crowd_v1_win, crowd_v2_win, crowd_s2_win, crowd_v3_win,
  crowd_v4_win, crowd_v5_win, crowd_v6_win, crowd_v5_win`, gain 0.65.
- Dynamic claps `309+venue*6+variant` (48): stems
  `clap_v1_1..6, clap_v2_1..6, clap_s2_1..6, clap_v3_1..6,
  clap_v4_1..6, clap_v5_1..6, clap_v6_1..6, clap_v5_1..6`
  (venue order battle/small1/small2/big/theatre/fest/arena/stone),
  per-venue gains `[0.40, 0.55, 0.55, 0.60, 0.35, 0.30, 0.30, 0.30]`.

Behaviour changes the hosts will hear once mirrored: phrase-complete
`slider_crowd1` cheer (ID 14) no longer fires (replaced by awarded
slides; ID 14/4/13 stay in host tables, now unqueued by gameplay);
win fires crowd_win instead of `flush`; fail adds the venue
`crowd_dnto_danger` reaction layer (already-mirrored 132-range);
streak-broken cues suppressed in tutorials; crowd loop now stops
during pause and restarts on resume (queue-driven, no host change
needed beyond the IDs above).

Suspected host-side items (noted, not Blood-fixable): lose music
slowdown (`game_lost` `slow_music` over `LOSE_MUSIC_SLOW_SEC` 2 s)
and practice-end −50 dB music fade are host stem behaviour and are
not rendered; `encore_yes/no` multi-layer cues and `vroom` remain
unwired everywhere.

## Commands / troubleshooting
- Full verify: `./tools/verify_port.sh` (check + test + web + macOS native on Darwin).
- Full asset rebuild: `./tools/build_assets.sh` (ARK extract → charts → multi charts → visual `ui.bin` chain incl. char_art → art meta → audio stems → SFX → tutorial data; needs `7z`, Python3+Pillow, ffmpeg+libvorbis or oggenc, clang, `~/.blood/bin/blood`). `build_trackfx.py` + `build_venue_shots.py` regenerate their metadata from expanded milo assets (run after `build_visual_assets`/milo parsing).
- Individual:
  - `python3 tools/build_visual_assets.py` (ui.bin + visual/milo/font/mesh/char metadata; copies/regenerates ui.bin in `port/assets`/`port/web/data`)
  - `python3 tools/build_char_art.py` (char_art section + metadata), `python3 tools/build_band.py` (band.bin + `band_meta.blood`; after `build_data.py`), `python3 tools/build_trackfx.py`, `python3 tools/build_venue_shots.py`
  - `python3 tools/build_data.py && python3 tools/build_multi_data.py && python3 tools/build_tutorial_data.py` (tutorial step after SFX)
  - `python3 tools/build_sfx_assets.py` (547 OGGs + meta/manifest; `--all-tutorial` for all languages)
  - `python3 tools/build_audio.py [--force] [--layers]`
  - `python3 tools/build_art_meta.py`, `python3 tools/build_ui_layout.py`
- Audit: `python3 tools/port_status.py`, `python3 tools/translation_audit.py`.
- Temp worktrees: `tools/wave_worktree.sh new <branch> [base]`, `tools/wave_worktree.sh clean` (worktrees under `tmp/`).
- Native smoke/screenshot from `port/`: `SDL_AUDIODRIVER=dummy GH2_SCRIPT="5:RETURN,10:RETURN,15:RETURN,20:RETURN" GH2_DEBUG=1 GH2_SHOT_FRAME=150 GH2_SHOT=/tmp/shot.bmp ./gh2-native`; `GH2_TEXT=...`, `GH2_UNLOCK_ALL=1`, `GH2_LAYERS=0`. Use `BLOOD_NO_VERDICT_CACHE=1` for uncached tests.
- Toolchain on this Mac: Blood at `~/.blood/bin/blood`, `lld`/`wasm-ld` (brew lld), `p7zip`, `sdl2-compat`, `pkg-config`, `ffmpeg`, `libvorbis`, `vorbis-tools`/oggenc, Pillow, fonts `font-liberation` + `font-urw-base35` (+ LiberationSansNarrow in `~/Library/Fonts`). `expanded/` extracted from the ISO in `~/Downloads` (symlinked as `Guitar Hero II.iso`).
