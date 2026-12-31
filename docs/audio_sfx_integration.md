# Audio engine + SFX integration (audio-engine + audio-integrate)

Whammy pitch bend and the Blood→host SFX event path, now wired to the
real decoded SFX/crowd/menu assets from `audio-sfx`
(`tools/build_sfx_assets.py`, `port/src/sfx_meta.blood`,
`docs/sfx_audio_manifest.md`: 226 files under `port/web/data/sfx/`).
Semantic event IDs in `port/src/audio_events.blood` map to the real
file basenames; the native and web host tables mirror that mapping,
including the dynamic per-venue crowd-loop ID ranges.

Goal-audio parity pass (this branch): the remaining original streams
are wired with their disc gains — synth.dtb **metamusic rotation**
(9 metaloops, −6 dB, 1 s fades) on the title/meta screens with
song-preview suppression (gh_stat 136/137), the **credits** stream on
the credits panel, **tutorial `bkgd_music`** backing on lesson detail
screens, multiplayer **`postshow_loop`**, per-venue **crowd intro**
(one-shot + sound.dtb `crowd_audio_delay` 1 s before the level loop),
**encore intro/outro** (outro loops its venue-dtb `loop_ms` window)
and stone **`wingame`** on campaign complete. `sfx_meta` now also
records per-crowd-stream volume/pan-raw/loop-ms and the metamusic
table from `synth.dtb` (`tools/build_sfx_assets.py`). Host mixers
gained fade in/out on music loops, seamless-loop crossfades (native)
/ loop points (web), cubic stem resampling (native + `vgs2wav`), and
web tab-hide context suspend. `tools/build_audio.py --layers` decodes
per-group song stems (drums/guitar/bass/rhythm) that sum to the
two-stem mix; hosts still play the two stems (identical sum).

## Whammy pitch bend

- Input: hosts already map held ArrowDown to `IN_WHAMMY` (1<<27)
  (web `main.js` keyMap, native `host.c` `gh_host_input`). No mouse
  whammy exists in either host.
- Game (`port/src/game.blood`): `g.whammy_deflect` (state.blood trailing
  field) moves toward 1 while the whammy is held on a sounding sustain
  (`update_play`, `whammy_held && sustaining_any` — this also drives the
  existing star-power recharge) and back toward 0 otherwise, at
  `1/(ms_to_full_pitch_bend)` per ms. Outside phase 2 (`tick`) it relaxes
  to 0, so menus/preview/pause never bend.
- Range: the original beatmatcher config (FUN_002480d0/FUN_0024d3d0,
  pinned in `gh.orig.default_controller_config`) is
  `pitch_bend_range=1`, `ms_to_full_pitch_bend=1000`. Full deflection is
  implemented as **+2 semitones** (ratio 2^(2/12) ≈ 1.12246, inside the
  original ±4-semitone bend display wrap, FUN_002333a8). Change
  `WHAMMY_MAX_SEMITONES` in game.blood to retune.
- Exports (integer ABI, both hosts): `gh_whammy_pitch` = ratio×1000
  (1000 neutral … 1122 full), `gh_whammy_deflect` = deflection×1000.
  Also `gh_stat` 93/94. Web `window.__gh.whammyPitch/whammyDeflect`.
- Native (`port/native/host.c`): band stem keeps the shared `g_pos`
  song clock; the guitar stem reads at its own `g_guitar_pos`, advanced
  by the smoothed per-sample ratio (linear interpolation). When the
  ratio is neutral the guitar position eases back toward the band
  position (≤0.25 samples/frame) instead of snapping. Loop wraps and
  play/load resync both positions. `gh_audio_pos_ms()` is therefore
  unaffected by bending.
- Web (`port/web/main.js`): only the guitar `AudioBufferSourceNode` gets
  `playbackRate.setTargetAtTime(ratio, …, 0.03)`. Song time comes from
  the unshifted band source's context clock (`play.startCtx`), so
  `currentPlayMs()`/pause capture stay correct. The guitar stem drifts
  by at most the bend over one sustain and re-syncs at the next
  `startBuffers` (song start, pause-resume, preview).

## Practice-mode speed (varispeed, feat-practice-audio)

Blood judges practice runs on a virtual clock advanced by
`dt * practice_speed/100` (`gh.ui_practice`, gh_stat 95 = speed %,
96/97 = section start/end ms, 98 = practice clock, 100 = loops). Both
hosts now varispeed **both stems** at `speed/100` while a practice run
is in phase 2/3 (1.0 in every other phase, including menu preview and
after quitting back to menus):

- Native (`port/native/host.c`): `g_pos` (band, the chart clock) and
  `g_guitar_pos` advance by the smoothed speed ratio per sample; the
  guitar stem multiplies in the whammy ratio, so the stems stay
  tempo/pitch-locked. `gh_audio_set_practice_speed` (main.c, fed from
  gh_stat 95 every frame) ramps with a ~57 ms per-sample tau
  (`SPEED_ALPHA`, `g_speed_cur`), so in-play arrow changes and
  practice-pause speed changes sweep gradually instead of clicking;
  play/seek restarts snap to the target. `gh_audio_pos_ms()` reports
  chart time (source frames), unchanged in meaning.
- Web: band source `playbackRate = speed/100`, guitar source
  `= speed/100 x whammy`, applied per frame via `setTargetAtTime`
  (50-60 ms tau) in `applyPlaybackRates`, and set immediately in
  `startBuffers`. `currentPlayMs()` follows the band rate (re-based
  on every rate change, wrapped into the section loop), so pause
  capture and hidden-tab freeze stay in chart time.

This was plain varispeed: pitch drops with the tempo (60% ≈ −8.8
semitones). **Goal-practicepitch** now implements the original
pitch-correct behaviour (below); varispeed remains as the explicit
fallback mode.

## Practice pitch correction (goal-practicepitch)

Original semantics, decoded from `sound.dtb` +
FUN_00121378/FUN_001224f0/FUN_00121ce0 (see also
`gh.orig.PracticePitchTuning`, gh_stat 52-56: slice_frames=3,
attack_ms=5, release_ms=5, linear_attack/linear_release stored flags):

- `pitch_correct` is loaded into the player group at startup
  (slice_frames, attack/release seconds, and the two flags stored as
  `value == 0` — DTB `linear_*=FALSE` therefore stores flag 1, i.e.
  *exponential* (non-linear) envelopes; hosts convert flag→linear
  mode as `flag == 0`).
- On a practice-speed change the tempo becomes speed/100 (game clock,
  `FUN_001224f0` stores it at +0xb8) and the track pitch becomes
  **1/speed** (`FUN_002398f0` → track +0x20), so tempo × pitch = 1.0:
  the pitch is preserved while the tempo slows. The whammy factor
  multiplies on top per track (band never bends).
- Every `slice_frames` ticks the streams are re-sliced
  (`FUN_00239988` → restart at the chart position), which is what
  makes the tempo change audible as repeated/dropped slices rather
  than a pitch drop; the pitch ratio itself is smoothed by the
  attack (rising) / release (falling) envelope.

Port implementation (both hosts, same algorithm as the native slice
engine described below):

- **Toggle**: pitch-correct is ON by default in practice runs
  (`practice_pitch_correct`, gh_stat 136; ratio target gh_stat 137 =
  100000/speed milli). Controls: practice setup PITCH row, in-run
  `T` key, and `T` in the practice pause. OFF = the previous plain
  varispeed (pitch drops with tempo).
- **Native** (`port/native/host.c`): when pitch-correct is on and the
  tempo ≠ 1, both stems render through a slice engine — source rate
  tempo×(1/tempo)=1.0 band / whammy guitar, read position re-anchored
  to the chart position every hop (slice_frames×735/4 samples,
  551 @ 3 frames), boundary crossfaded over the attack/release
  window (exponential weight, or linear when flagged). Speed-ratio
  changes follow the same attack/release envelope (one-pole tau =
  attack/release ms; constant-rate when linear) instead of the old
  fixed ramp. The chart clock (`g_pos`) always advances at the tempo,
  so `gh_audio_pos_ms()` and loop/seek sync are unchanged. At tempo
  1.0 (and in normal play) the exact direct varispeed path is used.
- **Web** (`port/web/pitchworklet.js`, loaded lazily via
  `audioWorklet.addModule('./pitchworklet.js')`): one
  `gh-pitch-stretch` worklet per stem running the identical slice
  algorithm (buffers transferred once per song; `loop` messages
  re-anchor on section changes; `params` messages carry
  speed/whammy/envelope per frame). `currentPlayMs()` model is
  unchanged (tempo basis). If AudioWorklet is unavailable or fails to
  load, the host permanently falls back to BufferSource varispeed
  for the session (documented degradation: pitch drops). The
  processor is unit-tested in Node (`tools/test_pitchworklet.mjs`:
  60% tempo pitch preservation by zero-crossing, varispeed fallback
  drop, loop wrap, whammy-in-stretch, envelope settle, stop/seek).
- Envelope reference math lives in Blood
  (`gh.ui_practice.pitch_envelope_step`, tested) so all three
  implementations share one definition.

Slice-repeat artifacts (periodic repeats every hop) are inherent to
the original mechanism and to this implementation; the 5 ms
crossfades keep them masked at the shipped tuning.

The whammy bend remains the only guitar-only ratio in normal play;
in pitch-correct practice the guitar source rate is
tempo×(1/tempo)×whammy = whammy, the band stem's is 1.0.

Section looping/resync (both hosts): playback loops
`practice_start..practice_end`; whenever `practice_loops` changes
(section completed) **or the practice clock jumps backwards** (R
restart, loops unchanged), the hosts re-seek the stems to the current
practice clock inside the section. Practice pause-resume likewise
seeks to gh_stat 98 (Blood's clock) at the current speed rather than
restarting the section or trusting the captured audio position. The
host-side loop wrap lands at the same chart position as Blood's loop,
so the re-seek mainly cancels drift from mid-section speed changes.

Commands to try: start a practice run at 60%, then change speed with
Left/Right mid-song and in the ESC pause menu ("CHANGE SPEED"), press
R to restart the section, and let the section loop — stems and gems
stay in sync throughout, and quit-to-menu preview returns to full
speed.

## SFX event queue (Blood side)

`port/src/audio_events.blood` (`gh.audio_events`): a fixed 32-entry ring
in `gh.Game` (`audio_sfx_queue`, no per-frame allocation; full ring
drops the oldest). API:

- `trigger(mut g, id)` — queue a known ID (unknown IDs ignored).
  `ui_flow` wraps it as `sfx_move`/`sfx_confirm`/`sfx_back`/`sfx_error`
  for the menu screens (also used by `ui_setlist`/`ui_options`).
- `loop_start(mut g, id)` / `loop_stop(mut g, id)` / `stop_all_loops(mut g)`
  — latched loop start/stop emission (`sfx_crowd_loop`/`sfx_star_loop`/
  `sfx_menu_music`).
- `sync_crowd_loop(mut g, venue, level)` / `stop_crowd_loop(mut g)` —
  dynamic per-venue crowd loop: IDs 100..131 (start) / 200..231 (stop)
  encode `venue*4+state` and resolve to the real
  `<venue>_crowd_<state>.ogg` stream (`crowd_state_for_level`: danger
  <0.15, poor <0.35, norm <0.65, good above; port bands on the
  normalized rock meter, whose warning level is 0.15). A venue/state
  change emits stop(old) then start(new) in queue order.
- `reset(mut g)` — clear queue (init/start_chart); a latched star loop
  is stopped explicitly, the crowd/menu-music latches are preserved so
  the next `sync_crowd_loop` stops the previous stream first.
- `streak_broken_id(multiplier)` — 2x/3x/4x streak-broken cue IDs.
- `tutorial_lesson_start_id(group, idx)` / `tutorial_lesson_vo_name` —
  lesson-intro VO IDs 40..53 and their `tutorial/eng/<id>` streams via
  the `sfx_meta` VO tables; `SFX_TUTORIAL_STOP` (54) stops all VO.
- `sfx_gain_milli(id)` / `crowd_loop_gain_milli(venue, state)` — the
  canonical per-event gains (permille) both host tables mirror.
- Host exports in game.blood: `gh_audio_sfx_count(g)`,
  `gh_audio_sfx_id(g, i)` (0 = oldest), `gh_audio_sfx_drain(g, n)`.

### Semantic → real SFX mapping

| Semantic ID | Real file (`data/sfx/<name>.ogg`) | Basis |
|---|---|---|
| 1 menu move | `button_toggle1` | ui/gen/sfx.dtb scroll/focus cue (group default) |
| 2 menu confirm | `button_select1` | sfx.dtb select/start default |
| 3 menu back | `button_back1` | sfx.dtb screen-back default |
| 4 note hit (legacy) | `sp_gemhit_elec1` | kept mapped; gameplay now fires the rotating variants 35..38 |
| 5 note miss | `miss_chink4` | ingame `miss_gtr` group (variants 4–9) |
| 6 overstrum | `miss_chink5` | same miss group, second variant |
| 7 star ready | `sp_available` | exact bank cue (meter full) |
| 8 star deploy | `sp_deployed` | exact bank cue |
| 9 star end | `sp_depleted` | exact bank cue |
| 10 pause open | `button_back1` | no pause cue in banks; reuse back default |
| 11 pause resume | `button_select1` | no pause cue; reuse select default |
| 12 song fail | `song_lose1` | crowd_lose centre layer in every venue bank (G2) |
| 13 song finish (legacy) | `flush` | kept mapped; the win path now fires the venue crowd_win (232..239) |
| 14 crowd cheer (legacy) | `slider_crowd1` | kept mapped; star-phrase complete now fires the sp_awarded slides (31..34) |
| 31..34 star awarded | `sp_awarded1..4` | star-phrase complete; variant rotates by phrase ordinal, gain 0.79 |
| 35..38 gem hit | `sp_gemhit1..4` | star gems / deployed-star hits; variant rotates by combo, gain 0.25 |
| 39 meter slide | `meter_slide` | HUD slide-in, 1.8 s after playback starts, gain 0.80 |
| 232..239 crowd win | `crowd_v<N>_win` | song-win path (game_won_msg), gain 0.65 |
| 309+venue*6+variant clap | `clap_v<N>_k` / `clap_s2_k` | beats while any player is in star mode, per-venue gains 0.30–0.60 |
| 15 big note (legacy) | `track_exp` | tutorial fallback; normal play uses dynamic 260..299 below |
| 16 menu error | `button_error` | sfx.dtb bad-select cue (locked/disabled entries) |
| 17 song start | `button_play1` | sfx.dtb play/start default; fired after `start_chart` |
| 18/19/24 sliders | `slider_band1` / `slider_gtr1` / `slider_crowd1` | options audio buses (slider_band/gtr/sfx cues) |
| 20/21 crowd loop (legacy) | `meta_crowdlp1` loop/stop | metagame crowd loop (unused by gameplay now; dynamic loops below) |
| 22/23 star loop | `sp_deploystart` loop/stop | deployed-SP loop sample (header loop) |
| 25/26 menu music (legacy) | `metaloop1_warpigs` loop/stop | fixed IDs kept for compatibility; Blood now emits the dynamic rotation below |
| 300..308/400..408 metaloop | `metaloop*` (synth.dtb order) loop/stop | metamusic rotation across starts, −6 dB, 1 s fades |
| 500..507/600..607 encore intro | `<venue>_encore_intro` loop/stop | encore-offer panel (venue dtb vol 0 dB + crowd bus) |
| 700..707 crowd intro | `<venue>_crowd_intro` one-shot | song start, before the delayed level loop |
| 800..807/900..907 encore outro | `<venue>_encore_outro` loop/stop | START_ENCORE world switch; loops its `loop_ms` window |
| 55/56 credits | `credits` loop/stop | credits panel (options.dtb: meta_music stop/start around it) |
| 57/58 tutorial backing | `bkgd_music` loop/stop | tutorial lesson detail (START_BG_MUSIC centre layer −6.02 dB) |
| 59/60 postshow | `postshow_loop` loop/stop | multiplayer endgame panels (multiplayer.dtb, layers −4.44 dB) |
| 61/62 wingame | `wingame` loop/stop | campaign-complete panel (stone stream; crowd-bus gain, no disc vol) |
| 27/28/29 streak broken | `streak_broken_2x/3x/4x` | exact bank cues by multiplier lost (≥2x only) |
| 30 tutorial intro | `tutorial/eng/v10001` | main_intro VO stream, on opening the TRAINING notice |
| 40..53 lesson intro VO | `tutorial/eng/v10101` … `v30401` | first stream of the lesson's tutorial_vo.dtb key (`gh.audio_events.tutorial_lesson_vo_name`), on opening the lesson detail screen |
| 54 tutorial stop | — (host command) | stops all playing tutorial VO one-shots (detail back-out, pre-play stop) |
| 55/56/57 tutorial backing | `tutorial102`/`tutorial202`/`tutorial205` loops | group tutorial songs under the lesson intro VO (detail screen) |
| 58 tutorial backing stop | — (host command) | stops all three backing loops (detail back-out / screen exit) |
| 59 track unfurl | `track_unfurl` | TRACK_EXTEND_SFX macro at gameplay start (`audio_ready`) |
| 60 track explode | `track_exp` | TRACK_EXPLODE_SFX macro on song win (game_won_msg) |
| 61/62 credits music | `credits` loop/stop | options credits screen |
| 63..68 meta people | `meta_people1..6` | synth.dtb menu ambience rotation (~15 s, phase 1 only) |
| 100+venue*4+state crowd | `<venue>_crowd_<danger\|poor\|norm\|good>` | per-song venue (`songs.VENUE_OF`) × rock-meter band |
| 200+venue*4+state | same name, stop only | never loads a file |
| 240+venue / 248+venue crowd Peak | `<venue>_crowd_good` (Peak gain) | kExcitementPeak state (G2); same file as Great |
| 132+venue*6+kind crowd reaction | `crowd_v<N>_upto_*/dnto_*` samples | excitement transitions (sound.dtb crowd_reactions) |
| 260+venue*5+variant big note | `blewbignote_v<N>_<k>` | blew_big_note world cue (venue SerialGroupSeq) |
| 76/77 tutorial hum | `bkgd_hum` loop/stop | bkgd_music cue -18 dB side layers |

Notes on the judgement calls:

- **Note hit**: there is no per-note hit sample in any bank — the
  guitar stem (unmuted while sounding) is the hit sound. Sounding
  `sp_gemhit*` on every note would double-trigger a foreign tick at
  note rate, so the sparkle fires only when the hit is a star-power
  gem (`gem_flags != 0`) or star power is deployed (g3: rotating
  variants 35–38 by combo instead of the single legacy ID 4).
  Perfect/good grades have no dedicated sample either; whammy has
  none (the hosts bend the guitar stem pitch instead, see top
  section).
- **Streak broken** fires in addition to miss/overstrum only when the
  lost streak was at ≥2x (combo ≥10/20/30), picking the matching
  `streak_broken_*x` cue; plain misses stay a single `miss_chink*`.
  game.dtb `end_streak` gates this on `blown_streak_feedback`
  (FALSE in tutorial per modes.dtb) and uses the band multiplier in
  co-op — both now honoured (g3).
- **Practice star power** (g3 fix): modes.dtb practice sets
  `star_power_disable`, but the whammy refill path lacked the guard
  the phrase-gain path had, so whammy could fill the meter (and fire
  STAR_READY / deploy) in practice. Both paths now honour it.

### Wired triggers

Gameplay (`game.blood`): star-gem/deployed hits (35–38 rotating
`sp_gemhit*`, chord leader only), misses (5), overstrum (6), streak
breaks (27–29; suppressed in tutorial per modes.dtb
`blown_streak_feedback`, band multiplier in co-op), star
ready/deploy/end + deploy loop (7/8/9/22; the shared loop stops only
when no player is deployed), star-awarded slides on phrase complete
(31–34, only where the energy grant happens — silent in practice),
star-mode claps on the 500 ms beat grid (309–356), meter slide 1.8 s
after playback start (39), dynamic crowd sync at `audio_ready` and
whenever the meter crosses a band in `update_play` (stopped on
pause-open, fail/finish/quit; restarted by the sync on resume),
pause open/resume (10/11), song fail (12 + venue dnto-danger crowd_lose
layer), song win (crowd_win 232–239 + track explode), song start on
every (re)start path including R shortcuts and pause/lose retry
(17, fired after the `start_chart` queue reset). Practice pause and
tutorial pause panels fire the same move/resume/back cues as the
regular pause (ui_practice/ui_tutorial).

Menus (`ui_flow.blood`, the former TODO, now done): focus moves
(1) and confirm/back (2/3) at every screen's move/continue/back and
click-activate sites — main, career difficulty, hub, venue, notice;
setlist row/tab/venue-jump moves, back, and continue
(confirm to the difficulty screen, song-start via `menu_to_play`);
options root/audio/video/data/memcard/bonus/credits/lag/pscan
navigation, toggles (confirm), slider previews per bus (18/19/24),
locked-entry errors (16), credits scroll (move only when the list
actually scrolls); pause/results/lose panel focus moves (1),
activates (confirm/back/song-start as appropriate). Title→menu:
the metamusic loop starts on the title screen and keeps playing
into the phase-1 meta screens (latched rotation, see below) instead
of stopping at the transition. Entering the credits panel stops
metamusic and loops the `credits` stream (55); leaving stops it
(56) and metamusic restarts next tick. The TRAINING notice also
plays the tutorial intro voice (30). Opening a lesson detail screen
plays that lesson's intro VO line (40..53: basic `v10101` tuning,
`v10201`, `v10301`, `v10401`, `v10501`, `v10601`; star `v20101`,
`v20103`, `v20201`, `v20301`; advanced `v30101`, `v30201`, `v30301`,
`v30401` — first stream of each lesson's `sfx_meta.VO_*` key via
`gh.audio_events.tutorial_lesson_vo_name`), preceded by a tutorial-VO
stop (54) so lines never overlap; leaving the detail screen (or the
tutorial screens) fires the same stop. Still not wired: in-lesson VO
feedback keys (playing_notes_miss_*, whammy_let_go, hit/great/miss
banks) — there is no playable tutorial lesson yet to drive them.

## Metamusic, credits, crowd intro/encore (goal-audio)

- **Metamusic rotation**: `gh.audio_events.menu_music_start` picks
  the next `synth.dtb` metamusic track (`sfx_meta.METAMUSIC_NAMES`,
  disc order) on every start, wrapping after the 9th; gain is the
  disc volume −6 dB (501‰) through the hosts' fx+master gains.
  `gh.game.metamusic_wanted_for(phase, screen, opt_screen)`: phase-1
  meta screens (main/hub/career-diff/notice/options/store/training/
  multiplayer/practice) play metamusic; venue/setlist/difficulty
  keep the song-select preview; the credits panel stops metamusic.
  The beat: tick() syncs start/stop after `update_menu` every frame,
  so screen changes take effect the same frame. Hosts read
  `gh_stat` 137 (`preview_suppressed`) and stop/never-start the
  preview while metamusic or credits owns phase 1.
- **Credits**: options `enter_sub(SUB_CREDITS)` starts the `credits`
  loop (437 s stream), `back_to_root` from credits stops it; the
  metamusic sync restarts on exit, matching options.dtb
  credits_panel enter/exit (`meta_music stop`/`start`).
- **Crowd intro + delay**: `audio_ready` fires the per-venue
  `<venue>_crowd_intro` one-shot (venue intro volume + crowd bus:
  −8 dB → 0.316, small2 0 dB → 0.794, stone −4.5 dB → 0.472) and arms
  the `sound.dtb crowd_audio_delay` (1 s) countdown; `update_play`
  ticks it with real frame dt (practice-safe) before
  `sync_crowd_loop` starts the level loop. The intro is a 21 s bed,
  so crowd audibly beds in over the first second rather than
  starting cold with the song.
- **Encore**: the encore-offer interstitial loops
  `<venue>_encore_intro` (0 dB venue + bus = 0.794); accepting
  (START_ENCORE) stops it and starts `<venue>_encore_outro` looping
  its venue-dtb `loop_ms` window (native crossfade / web
  loopStart/End); `audio_ready` stops the outro when the song
  starts. Campaign complete loops stone `wingame` (no disc volume
  recorded; crowd-bus gain only). Multiplayer results (finish or
  elimination) loop `postshow_loop` per multiplayer.dtb panels;
  `stop_all_loops`/`reset` stop every panel loop (latched).
- **Tutorial backing**: opening a lesson detail starts the
  `bkgd_music` loop (the START_BG_MUSIC centre layer) plus the
  `bkgd_hum` loop (IDs 76/77, −18 dB layers; one centred voice is
  per-ear identical to the hard-L/R layer pair on the mono sample),
  stopped on detail exit / leaving training. In-lesson playback uses
  the tutorial102…206 backing stems (virtual charts 64–72) as the
  switch_to_song tracks; those VGS are 4-channel (drums+guitar =
  the two stems), so two-stem playback is already the layer split.

## Host mixer fidelity (goal-audio)

- **Loop fades** (synth.dtb `fade_rate` 1.0 = 1 s): music/crowd/
  panel loops fade in/out linearly in both hosts (native voice
  envelope in `host.c`, WebAudio gain ramps in `main.js`); the
  star-power swell loop stays immediate. A stop+start of the same
  loop crossfades (native treats a fading-out voice as not playing).
- **Seamless loops**: native loop voices crossfade 256 samples
  (~5.8 ms) across the loop boundary within their loop window;
  web uses `loopStart`/`loopEnd` for encore outro.
- **Resampling**: native song-stem reads (practice/whammy varispeed)
  and SFX load-time resampling use Catmull-Rom cubic interpolation
  instead of linear; `tools/vgs2wav` likewise decodes VGS channels
  with cubic upsampling to 44.1 kHz.
- **Media pause (web)**: hiding the tab suspends the AudioContext
  (SFX loops freeze with the song stems), visible resumes it.
- Preview→preview crossfades and crowd Peak/pan are done in the
  G2-audio pass below. Still not rendered: the synth.dtb fx cores
  (recorded in `sfx_meta.SYNTH_FX_*`; −96 dB feedback = inaudible
  repeats, and the EE decomp contains no FX render path — mixing is
  IOP-side, so no wet echo is invented).

## G2-audio parity pass (four layers, crowd Peak/pan, venue banks)

- **Four-layer song stems**: `tools/build_audio.py --layers` decodes
  `<id>_drums/_guitar/_bass/_rhythm.ogg` (the named `song.tracks`
  groups plus the unnamed channels as drums; the groups partition
  the channels). Layers are decoded at the *exact* two-stem joint
  scale (new `vgs2wav --scale`: measure the raw two-stem peak at
  0.1×, then decode every layer at the shared scale), so the shared
  `<id>_guitar.ogg` is identical in both modes and the layers sum to
  the full mix (verified: drums+bass vs band corr 0.991, RMS ratio
  1.001 on shoutatthedevil; mother drums == band exactly). Both
  hosts prefer layers when the drums stem decodes and fall back to
  the two-stem files per song otherwise (native `GH2_LAYERS=0`
  forces two-stem). Role law (pure, tested in
  `gh.audio_events.stem_*`): guitar = performer-gated core-1 stem
  (whammy bend only there), drums/bass/rhythm = band bus at the
  chart clock; practice varispeed on all roles, pitch-correct slice
  source rates 1.0 (band-like) / whammy (guitar) in both hosts
  (native slice array per role, web worklet node per role). Disc
  channel vols/pans are baked into the layer OGGs; `mute_fx` still
  silences only the fx/SFX bus. Tutorial backings are 4-channel
  (drums+guitar), so their two stems already are the layers.
- **Venue banks**: `tools/build_sfx_assets.py` now also parses the
  eight `world/<venue>/gen/<venue>_bank.milo_ps2` banks (SerialGroupSeq
  `blew_bignote.cue` + WaitSeq handled; cue ids prefixed `<venue>_`,
  samples keep venue-versioned stems): blewbignote variants, crowd
  reactions (`crowd_upto_*/dnto_*`, `crowd_begin/win/lose`), claps,
  `song_lose1` (byte-identical in all venues), encore yes/no, vroom.
  Wired: big-note variants (above), fail `song_lose1` (above), and
  crowd reactions on excitement transitions (dynamic IDs 132..179;
  `sync_crowd_loop` fires upto_<new>/dnto_<new> from the venue-bank
  cue layer gains + crowd bus — see `CROWD_REACTION_GAIN_MILLI`).
  Decoded but not wired at G2 time: `claps`, `encore_yes`/`encore_no`,
  `vroom`, `crowd_win`. **g3-audioevents update** (decoded
  `ui/gen/game.dtb` + `config/gen/sfx_macros.dtb` with
  `tools/dtb.py`): `claps` and `crowd_win` are now wired (above);
  `encore_yes`/`encore_no` (multi-layer; the encore streams already
  cover those panels) and `vroom` (endgame enter) remain unwired.
- **Crowd Peak + pan**: Peak is now a fifth excitement state
  (`CROWD_STATE_PEAK`, meter >= 0.85 in the port bands): same `good`
  file at the venue Peak volume (`sfx_meta.CROWD_PEAK_DB_X10`,
  gains 237–398 permille), dynamic IDs 240..247/248..255 in Blood
  and both hosts. Pan tokens: the original loader
  (FUN_00123c60/FUN_00123d08) reads the token as a float and calls
  SetPan(-token, ch0)/SetPan(+token, ch1) — the same method the
  song-track code drives with -1/+1 hard pans — so the port clamps
  per channel (`crowd_pan_channel_centi`); every disc token (1/3/34)
  clamps to the identity hard-L/hard-R pair, i.e. a centred voice on
  the stereo recording (hosts keep pan 0 for crowd, now by law
  rather than by omission).
- **Preview crossfade**: preview→preview song switches crossfade
  over the sound.dtb `song_select.fade_rate` (1.0 s) in both hosts
  (native: outgoing stem set retires into a fade slot that keeps
  rendering full-speed while the incoming set fades in; web:
  per-source gain nodes ramp old sources out / new sources in).
  Hard loads remain for game starts and suppressed previews.
- **Remaining disc tables recorded** (`sfx_meta`, from the builders):
  sound.dtb extras (`SOUND_CROWD_REACTIONS`, streaming_vo volume,
  song_select triple, practice default speeds), synth.dtb IOP limits
  + fx cores (`SYNTH_IOP_*`, `SYNTH_FX_*` — chain FALSE, echo
  -9 dB/0.5 s and LargeStudio -8.5 dB, both feedback -96 dB ≈ 1.6e-5
  linear: repeat taps are inaudible and the EE decomp has no FX
  render path, so no echo is rendered), and modes.dtb audio flags
  (`MODES_*`: practice/tutorial crowd off, practice/attract
  star-power disable, tutorial blown-streak feedback off, career
  encore_fx on — behaviour the port already implements, now pinned
  by generated constants + tests).
- **Host APIs**: native `gh_audio_load_layers[_x]` /
  `gh_audio_load_x` (fade-aware), web `stemRoles()` +
  `window.__gh.stemMode/stemRoles`; SFX cache raised to 512 files
  (native) for the venue-bank + VO name space.

### Big notes (goal-practicepitch)

Decoded from `config/gen/midi_parsers.dtb`: `BIG_NOTE_MAPPING` maps
pitch **110** → event 110 for the `big_note_parser_guitar/bass/
rhythm` parsers on PART GUITAR/PART BASS/PART RHYTHM. FUN_00110cc0
loads the pitch-110 starts (beats, tick/480) per player;
FUN_00110e78 fires `blew_big_note` from the note-end paths
(FUN_00111358, FUN_00112348) when the ended note's beat is inside
[entry − 0.2, entry + 0.2) beats (cursor advances on reach, even on
overshoot). `ui/gen/game.dtb` handles `blew_big_note` by playing
`blew_bignote.cue` through the world when crowd_audio is enabled
(`modes.dtb` practice: crowd_audio FALSE — no cue in practice).

Port: `tools/build_data.py` extracts PART GUITAR pitch-110 notes
(64 songs: 0–29 markers, 19 songs have none) into a trailing
charts.bin block per difficulty blob — `(start_tick, start_ms,
win_lo_ms, win_hi_ms)`, windows tempo-converted from ±0.2 beats at
build time (the port judges in ms and has no tempo map). Blood
loads them in `start_chart` into `big_notes.pending` (f32 ms,
capacity widened 16 → 32 in `gh.orig.BigNoteState` — the original
vector is dynamic; elephantbones needs 29) and checks on the same
note-end transitions (`gh.game.big_note_check_on_note_end`: tap
hit/miss, sustain complete/release; pure logic in
`big_note_check_pure`, unit-tested). On fire: `runtime.big_notes_fired`
(gh_stat 68) increments, the BIG NOTE HUD flash shows
(`big_note_flash_until_ms`, gh_stat 141), and the venue's
`blewbignote_v<N>_<k>` sample plays (dynamic IDs 260..299, variant
rotating by big-note ordinal; the fixed SFX_BIG_NOTE/`track_exp` ID
15 remains the tutorial fallback) unless in practice mode. The
samples come from the per-venue world banks (G2-audio below) —
`blew_bignote.cue` is the SerialGroupSeq in each
`world/<venue>/gen/<venue>_bank.milo_ps2`.
Practice section loops/R rewind the cursor
(`big_note_rewind_to`) so markers re-fire per pass. P2 does not
check (shared chart/audio; would double-fire).

### Practice sections from MIDI markers

The same build emits EVENTS-track `[section NAME]` starts per blob;
`gh.ui_practice.refresh_sections` now sections practice by those
musical boundaries (keeping only sections containing notes, plus an
implicit leading section; ends = next kept start, last = last note
end), replacing the note-cluster derivation as the preferred path
(cluster derivation remains the fallback for blobs without the
block; pure forms `marker_section_*` are unit-tested).

### Other cues finished here

- **Track unfurl/explode**: `track_unfurl` (TRACK_EXTEND_SFX) fires
  at `audio_ready`; `track_exp` (TRACK_EXPLODE_SFX) fires with the
  song-finish cue on the win path (game.dtb `game_won_msg` track
  explode; not on fail).
- **Fail jingle** (G2-audio): the venue banks carry `crowd_lose`
  (dnto_danger + dnto_poor + `song_lose1` centre sting); ID 12 now
  plays `song_lose1` at 0.72 (≈ the −2.5/−3.1 dB centre layer)
  instead of the `meter_slide` stand-in.
- **Tutorial backing**: lesson detail screens loop the group song
  (tutorial102/202/205, IDs 55-57, gain 0.35) under the intro VO;
  ID 58 stops backing on detail back-out and tutorial-screen exit.
- **Credits**: the `credits` stream loops on the options credits
  screen (IDs 61/62, enter/exit hooks in ui_options).
- **Menu ambience**: `meta_people1..6` (IDs 63-68) rotate every
  ~15 s in phase 1 (synth.dtb meta_people sequence, 10-20 s),
  mixed under the song-select preview.
- **Practice crowd**: `modes.dtb` practice sets crowd_audio FALSE —
  `audio_ready` no longer starts a crowd loop for practice runs
  (and stops any latched one).
- **Song-select preview**: unchanged behaviour, now documented as
  the matched original rules: preview window from songs.dtb,
  full speed, loop_forever (sound.dtb `song_select.loop_forever`),
  and −6 dB song_select attenuation on top of master (Blood
  `master_gain` phase 1). The 1.0 fade_rate loop crossfade is not
  reproduced (preview segments loop hard; segments are authored
  preview loops in the source data).
- **Pause/resume**: song stems stop in pause and resume on Blood's
  clock in both hosts (unchanged); SFX loops (crowd/star/menu) keep
  their prior behaviour across pause.

## Asset contract (real assets landed)

- Files are produced by `python3 tools/build_sfx_assets.py` into
  `port/web/data/sfx/<name>.ogg` (gitignored; regenerate on a fresh
  checkout — see Verification). `<name>` is exactly
  `gh.audio_events.sfx_name(id)` for fixed IDs, and
  `<venue>_crowd_<state>` for dynamic crowd IDs 100..131. Stop IDs
  (`*_STOP`, crowd 200..231) are stop commands — no files. The
  tutorial intro name contains a slash (`tutorial/eng/v10001`), which
  both hosts' path joins handle as a subpath.
- Web: files live in `port/web/data/sfx/` and are served as
  `./data/sfx/<name>.ogg` (fetch on first use, `decodeAudioData`,
  cached; 404/decode failure → cached silent, one console warning).
  `build-web.sh` does not clean `web/data/`, so they survive rebuilds.
  Serve `port/web` as usual (`python3 -m http.server`).
- Native: same relative dir `web/data/sfx/<name>.ogg` from `port/`
  (run the binary from `port/`, as with song audio), or override with
  `GH2_SFX_DIR=<dir>`. A `port/web/data/sfx/…` fallback is tried when
  run from the repo root. Decoded on demand with stb_vorbis and
  resampled to 44100 Hz at load; missing files are cached-failed and
  silent (one stderr line). 64-file cache (24 fixed names + per-venue
  crowd streams), 16 simultaneous voices.
- Pan/stereo (goal-practicepitch): the shipped SFX files are mono
  samples (bank layers are not baked in), so hosts apply the
  per-event pan from `gh.audio_events.sfx_pan_centi` at playback —
  native constant-power gains normalized to unity at centre (centred
  voices are unchanged), web `StereoPannerNode`. Only
  `sp_available`/`sp_depleted` pin an off-centre dominant layer
  (pan +0.25) in the manifest; symmetric L/R layer pairs collapse to
  centre on the mono file (documented limitation). The stereo
  *option* (gh_stat 139) now does what sound.dtb specifies: off →
  Blood master gain uses `master_volume_mono` −4 dB (was −1.5 dB
  stereo regardless) and both hosts downmix to mono (native
  L/R average; web splitter→0.5-gains→merger sum). There is no mic
  path in GH2 (that arrives in later Harmonix titles); nothing to do.
- Volume: both hosts scale SFX by the fx ladder
  (`gh_fx_gain`/10000, so mute_fx silences them) and the master gain,
  times a per-event gain mirrored in `port/native/main.c`
  (`SFX_EVENTS` + `CROWD_GAIN`) and `port/web/main.js` (`SFX_EVENTS` +
  `CROWD_GAINS`) — keep all tables in sync with the canonical
  `gh.audio_events.sfx_gain_milli` / `crowd_loop_gain_milli` (permille).
  The feat-practice-audio rebalance (from the manifest layer/venue
  volumes in `docs/sfx_audio_manifest.md`): menu cues 0.55-0.70 (were
  a flat, harsh 0.9 over the preview); miss 0.85 / overstrum 0.80 and
  streak-broken 0.40/0.50/0.65 kept clear of the stems; star cues
  0.60-0.75 with the gem-hit sparkle down at 0.25 (bank layer −13.1 dB)
  and the deploy loop at 0.40 (−8 dB layer); legacy crowd loop 0.24;
  menu music (metamusic) 0.501 (synth.dtb −6 dB; was a hand-tuned
  0.45 for the single warpigs loop); tutorial VO 0.90. Panel loops:
  credits 0.501, tutorial backing 0.500 (layer −6.02 dB), postshow
  0.600 (layers −4.44 dB), wingame 0.794 (crowd bus only); encore
  intro/outro 0.794 (venue 0 dB + bus); crowd intro per-venue above.
  Crowd loops are now a subtle bed
  per venue/state — venue dtb volume (−6…−14 dB) plus `crowd_volume`
  −2 dB, i.e. 0.158 (big/stone norm) … 0.398 (battle danger) instead
  of the old flat per-state 0.35-0.45. Gameplay/menu music does not
  interfere with song audio: the title metaloop plays only in phase 0
  (no preview there), phase-1 menus keep the hosts' song preview, and
  pause still stops the song stems in the hosts while SFX loops
  (crowd/star) keep their prior behaviour.
- `blood test` asserts every fixed mapping name and every dynamic
  venue×state crowd name resolves in `sfx_meta`, every lesson VO name
  (40..53) resolves through the `sfx_meta` VO tables, and the gain
  helpers keep the category ordering above (menu < miss, sparkle <
  stings, loops < VO, crowd bed within 100..500 permille).

## Verification performed on this branch

Audio-engine branch: `blood check`, `blood test`, `./build-web.sh`,
`./build-native-macos.sh`, `node --check port/web/main.js`, native
dummy-audio smoke with `GH2_SCRIPT`.

Audio-integrate branch (this mapping): assets rebuilt with
`python3 tools/build_sfx_assets.py` (351 outputs, 0 failures),
`blood check && blood test` (incl. the new mapping-resolution tests;
the four `size_of<gh.Game>()` offset asserts in
font/mesh/milo/visual tests moved 16867360 → 16867368 for the +8
appended latch bytes), `./build-web.sh`, `./build-native-macos.sh`,
`node --check port/web/main.js`, and a native dummy-audio smoke run
with song stems + real `data/sfx/*.ogg` present. A subjective
in-browser listen test is still worth doing on main after merging
(balance of miss/star/crowd cues against the stems).

Goal-audio branch: `build_sfx_assets.py --meta-only` regenerated
`sfx_meta.blood` (+crowd vol/pan/loop tables, metamusic table) and
this manifest; `blood check` ok; `blood test` 3766 pass uncached
(incl. 5 new tests: metamusic rotation/screens, panel loops,
encore/crowd-intro resolution + loop windows, crowd delay; the four
`size_of` asserts moved +8 for the appended latch fields);
`node --check port/web/main.js`; `./build-web.sh` and
`./build-native-macos.sh` pass; `vgs2wav` recompiled and
`build_audio.py --layers` verified on 2 songs (drums+bass layers
correlate 0.99 with the full band stem after lossy encode at the
joint-normalization scale). A subjective listen test (metamusic in
menus, crowd intro bed, credits) is still worth doing on main.

Goal-practicepitch branch: `blood check && blood test` (new tests:
pitch ratio/envelope, marker sections, big-note pure check, mono
master dB, new SFX IDs/pan; the four `size_of<gh.Game>()` asserts
moved 29124216 → 29124552 for the +336 trailing bytes),
`node --check` on both JS files + `node tools/test_pitchworklet.mjs`
(6 assertion groups), `./build-web.sh`, `./build-native-macos.sh`,
native dummy-audio practice smokes (setup screen at 60% with
PITCH CORRECT, T-toggle to VARISPEED, screenshots), and a Node WASM
harness driving the real tick into a practice run (marker sections
12, section 5123–25483 ms, 11 big-note markers loaded for
shoutatthedevil, T-toggle ratio 1666↔1000). `build_sfx_assets.py`
not rerun: no new sample files (all new IDs reuse existing
`sfx_meta` entries). A subjective listen test of the stretch
quality + big-note cue balance is still recommended on main.

G2-audio branch: `build_sfx_assets.py` regenerated `sfx_meta.blood`
+ this manifest (venue banks: 253 unique samples / 422 SFX ids;
full decode run 547 outputs, 0 failures) and
`build_audio.py --layers --force` decoded all 64 songs (64 drums,
47 bass, 1 rhythm/gemini; no failures). `blood check && blood test`
3838 pass uncached (6 new tests: crowd Peak/pan, crowd reactions,
big-note variants + fail sting, tutorial hum, stem gain/rate math,
synth-fx/modes/sound tables); `./build-web.sh` and
`./build-native-macos.sh` pass; `node --check` on both JS files and
`node tools/test_pitchworklet.mjs` pass; native dummy-audio smokes
(title→menu preview with a layered song, into gameplay phase 2).
Layer-sum check: drums+bass vs two-stem band corr 0.991 / RMS ratio
1.001 (shoutatthedevil), drums == band exactly (mother, 4ch). A
subjective listen test (layer balance vs two-stem, preview
crossfade, crowd Peak/reactions, blewbignote level) is still
recommended on main.

## g3-audioevents pass (Blood-side audit vs game.dtb)

Decoded `ui/gen/game.dtb`, `config/gen/sfx_macros.dtb` and
`config/gen/sound.dtb` with `tools/dtb.py` and audited every
gameplay trigger in `update_play`/`update_play_p2` against them.
Fixes (all Blood-side; hosts must mirror the new IDs — exact tables
in HANDOVER.md):

- **Star-mode claps wired** (were decoded-but-unwired): game.dtb
  `beat` plays `CLAP_SEQUENCE` (0.9 beats delayed) while any player
  is in star mode; tutorial runs excluded. Port: dynamic IDs
  309–356 on the 500 ms beat grid, per-venue gains from the clap
  cue layer averages.
- **Phrase complete**: the `slider_crowd1` stand-in cheer replaced
  by the bank's `sp_awarded1..4` slides (31–34, rotating), fired
  only where the energy grant happens (silent in practice /
  phrase-boost-suppressed lessons).
- **Gem hits**: rotating `sp_gemhit1..4` (35–38 by combo) instead of
  the single legacy sample on every star gem / deployed hit.
- **Meter slide** (39) 1.8 s after playback starts (game.dtb
  `intro_start_msg` → `slide_meter_in`), real-dt countdown.
- **Win**: venue `crowd_win` samples (232–239) replace the `flush`
  stand-in (ID 13 kept mapped, no longer fired); track explode
  unchanged.
- **Fail**: venue `crowd_dnto_danger` layer added beside
  `song_lose1` (the `crowd_lose` cue's side layer), both hidden on
  the P2-elimination path too.
- **Streak-broken gating**: suppressed in tutorial
  (`blown_streak_feedback` FALSE, modes.dtb), band (shared)
  multiplier in co-op for P2 miss/overstrum.
- **Practice whammy leak fixed**: whammy refill + deploy now honour
  practice `star_power_disable` (was fillable via whammy alone).
- **Pause**: crowd level loop stops on pause-open (world panel
  paused on disc) and restarts via the sync on resume; practice and
  tutorial pause panels gained the move/resume/back cues they were
  missing.
- **Competitive star loop**: one player's star expiry no longer
  stops the shared deploy loop while the other player is deployed.

Still unwired (documented): `encore_yes`/`encore_no` multi-layer
cues and `vroom`; the lose music slowdown (`game_lost` →
`slow_music`, 2 s) and practice-end music fade are host-side stem
behaviour. `blood test` 3911 pass (4 new g3 tests: awarded/gemhit/
meter resolution, crowd-win range, clap ids/gains/beat scheduling,
queue sequences). Builds + native smoke on this branch: see
HANDOVER.md g3 notes. A subjective listen test of claps/awarded/
crowd-win levels is recommended on main.
