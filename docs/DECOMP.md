# Instruction-level decompilation workspace

This is the instruction-level decompilation/port workspace for the PS2 executable
`SLES_544.42` (MIPS III, 3,575,088 bytes, stripped, `.text` at `0x00100000`).

## Toolchain used here

- Ghidra 12.2 PUBLIC headless (`analyzeHeadless`), JDK 25
- **ghidra-emotionengine-reloaded v2.1.39** extension (R5900/MMI/VU0 SLEIGH support), installed in
  `tmp/ghidra_12.2_PUBLIC/Ghidra/Extensions/ghidra-emotionengine-reloaded`
- Correct processor language is **`r5900:LE:32:def0ault`?** no: `r5900:LE:32:default` (the default
  auto-detected `MIPS:LE:64:...` language mis-decodes most R5900 MMI instructions: 8,572 functions
  failed or truncated; with the R5900 extension all 11,489 functions decompile cleanly)
- Project generated under `decomp/ghproj3/` (ignored by git; rebuild with the command below)
- Scripts in `tools/ghidra/`

```sh
export JAVA_HOME=/usr/lib/jvm/java-25-openjdk-amd64
GHIDRA=/path/to/ghidra_12.2_PUBLIC
mkdir -p decomp/ghproj decomp/out
$GHIDRA/support/analyzeHeadless decomp/ghproj3 GH2 -import disc/SLES_544.42 -processor r5900:LE:32:default
$GHIDRA/support/analyzeHeadless decomp/ghproj3 GH2 -process SLES_544.42 -noanalysis \
  -scriptPath tools/ghidra -postScript ExportInventory.java decomp/out3
$GHIDRA/support/analyzeHeadless decomp/ghproj3 GH2 -process SLES_544.42 -noanalysis \
  -scriptPath tools/ghidra -postScript ExportDecompiled.java decomp/full3 1000000 30
python3 tools/ghidra/map_string_xrefs.py decomp/full3/decompiled.c decomp/out3/strings.tsv decomp/out3/function_strings.tsv
```

`ExportInventory.java` (R5900 project) writes:

- `functions.tsv`: all **11,489** non-external functions with entry, Ghidra name, size, parameter count, call count
- `strings.tsv`: **56,765** strings (including overlapping/embedded string tables)
- `blocks.tsv`: memory blocks (`.text`, `obj_load`, `.vutext`, `rnd_load`, `rnd_draw`, `.data`, `.rodata`, `.sbss`, `.bss`, DVP overlays, EE/IOP memory maps)

`ExportDecompiled.java` wrote all **11,489** functions with 0 failures / 0 truncations
(`decomp/full3/decompiled.c`, ~12 MB, 0 `bad instruction` / 0 `halt_baddata`).
`map_string_xrefs.py` attaches literal-address string references to 2,633 functions, giving semantic
anchors such as:

- `FUN_0011bfe8` — scoring/star-power config (`scoring`, `star_power`, `points`, `error_class`, `streaks`)
- `FUN_0011c808`, `FUN_0011ca28` — star-rating score thresholds (`scoring.star_ratings.coop.max_scores`, `thresholds`)
- `FUN_0012a300` — `scoring.points` head/tail config
- `FUN_00114d38` / `FUN_00115400` — player matcher handlers (`hit_p%i_fret%i`, `player_matcher_handlers`, `beatmatcher`, `audio`)
- `FUN_00243d78` — beatmatcher parser (`beatmatcher.parser.hopo_threshold`, tracks)
- `FUN_00245030` — beatmatcher watcher (`ignore_durations`, `num_slots`, `phrase_slot`, `player_slot`)
- `FUN_0014f550` / `FUN_0014f8f0` — `deploy_star_power` / `star_power_ready`
- `FUN_00317250` — `Scoring.MultInfo` type registration

`DecompileStrings.java <outdir> <substring>` locates strings and decompiles referencing functions
when references are available. Note the binary's data is addressed through DTA tables/GP-relative
MIPS sequences, so many config key strings have no direct pointer xref in the initial auto-analysis.

## What has been recovered from the binary/config DTBs so far

Decrypted `expanded/config/gen/*.dtb` (Harmonix DTB format, `tools/dtb.py`) gives exact game tuning:

- `scoring.dtb`
  - `points`: head 50, tail 25 (25 ticks per beat in GH1/2)
  - `error_class`: perfect 30 ms, good 70 ms
  - `streaks`: 10 -> x2, 20 -> x3, 30 -> x4
  - `star_power`: ready_level 0.5, star_phrase 0.25, deploy_rate 0.125/s (8 s), multiplier 2,
    whammy_rate 0.034, whammy_speed 0.05, whammy_timeout 0.5, min_length 2.0, crowd_boost 6
  - `crowd`: per-difficulty note_weight/range/free_ride/warning_level/lose_level
  - `star_ratings.thresholds_section`: 40, 60, 80, 90
- `beatmatcher.dtb`
  - `watcher.slop`: 100 (timing window)
  - `parser.hopo_threshold`: 170 ms
  - `ingame_stats.missed_slop_threshold`: 200 ms
- `modes.dtb`, `midi_parsers.dtb`, `beatmatch.dtb`, `track_graphics.dtb`, `gh2.dtb` (more to port)

Direct translations live in `port/src/orig/*.blood` (split from the former `original.blood`) and are covered by Blood tests
(`blood test` runs 190 test blocks):
(`blood test` runs 190 test blocks):
(`blood test` runs 190 test blocks):
(`blood test` runs 190 test blocks):
(`blood test` runs 190 test blocks):

- `FUN_0011c300` (`error_class`), `FUN_0011c340` (`tail_ticks`, rounded
  half-away-from-zero), `FUN_0011c3b8` (`streak_multiplier`), `FUN_0011ca28
  (`star_rating` using base-score multipliers 2.0 / 2.8), `FUN_0011bd20` star-power
  config and `FUN_0011cea0` pan law.
- `FUN_00243d78` parser config (`default_watcher_config`): `hopo_threshold = 170 ms`,
  `parser_note_is_hopo`; HOPO flags are now computed inside Blood (`game.blood
  apply_hopo_flags`) instead of precomputed by `tools/build_data.py`.
- `FUN_00245030` watcher config: defaults `num_slots = 5`, `phrase_slot = 7`,
  `player_slot = 9`, `watcher_slot_for_fret`, plus the `watcher.ignore_durations`
  loaded boolean (default false).
- `FUN_00114d38` player matcher hit-event naming
  (`hit_p%i_fret%i` -> `player_hit_event_id`).
- `FUN_0014f550` / `FUN_0014f8f0` star-power deployment event at `ready_level = 0.5`;
  duration follows `deploy_rate = 0.125/s` proportionally to stored meter
  (500 units -> 4 s, 1000 -> 8 s) instead of the old fixed 8 s.

- Stateful `PlayerMatcher` (`FUN_00115680` controller fret bits -> slots 0..4,
  `FUN_00114d38` hit/miss callbacks with `hit_p<player>_fret<fret>` event ids, and
  `FUN_00115400` controller-change rebinding) and stateful `TrackWatcher`
  (`FUN_00245030` note hit/miss/HOPO/phrase/star-power-ready/deploy event state) are wired
  into `game.blood`'s hit/miss/phrase/star-power paths and exposed via `gh_stat`.
- `TrackParserState` (`FUN_00243d78`) now drives chart HOPO flag construction at runtime.
- `SlotEvents` (`FUN_0024bc20`, `FUN_0024c3e8`, `FUN_00244860`) ports the beatmatcher
  per-slot event vectors, bitset active state, duplicate removal scan, max event-end update
  and current-fret event tracking wired into `matcher_update_frets`.
- `FUN_00116a38` swing callback (`matcher_on_strum`): strum-bar presses are counted and an
  overstrum (no note accepted) breaks the combo/current phrase exactly as the player-matcher
  callback path does; wired into `update_play` and exposed through `gh_stat` 17/18.
- `FUN_00115c40` hit callback path, `FUN_00116160` miss callback path and `FUN_00116778`
  pass/whoosh path are reflected in the matcher/watcher event dispatch (`EVENT_HIT`,
  `EVENT_MISS`, `EVENT_HOPO`, `EVENT_PHRASE`, `EVENT_SP_READY`, `EVENT_SP_DEPLOY`).
- `FUN_0011e2b8` (star_gem_hit / phrase_captured), `FUN_0011e7c8` (phrase_miss),
  `FUN_0011eb00` (start_using / stop_using), `FUN_0011dd30` (meter update/depletion) and
  `FUN_0011dba0` constructor semantics are ported as the `TrackWatcher` star-power capture
  state machine (`CAPTURE_IDLE/MISSED/CAPTURING/CAPTURED`, `EVENT_PHRASE_MISS`,
  `EVENT_START_USING`, `EVENT_STOP_USING`, `EVENT_DEPLETED`). Phrases with zero gems fail,
  all-hit phrases award `star_phrase = 0.25`, crossing `ready_level = 0.5` emits
  `EVENT_SP_READY`, deploy emits `EVENT_SP_DEPLOY` + `EVENT_START_USING`, and the 4 s/8 s
  proportional timer emits `EVENT_DEPLETED` on expiry.

- **Star-power gem callbacks and exact phrase capture** from `FUN_0011da68`/`FUN_0011da90`/
  `FUN_0011dab8` (star-gem flag bits 0/1/2: phrase start, in phrase, phrase end),
  `FUN_0011e9e0` (record last gem index and phrase-start counter), `FUN_0011e2b8`
  (star gem hit: state 0 idle, 1 missed, 2 capturing, 3 captured; start/end flags decide
  capture, and using star power misses any phrase gem), `FUN_0011e7c8` (phrase miss event)
  and `FUN_0011e6a8` (note-end / explicit `-1` phrase-end transition). `game.blood` now
  derives the three flag bits per note from the active star phrase (first/last note in the
  phrase), feeds them through `watcher_note_hit_ex` / `watcher_note_miss_ex`, and closes
  unfinished phrases with the explicit `-1` end call before awarding meter.
- **Star rating threshold helpers** from `FUN_0011c558` (scan rating table from highest
  index down to 1, compare `threshold * max_score <= score`, return index + 3) and
  `FUN_0011c670` (rating 3 sentinel; otherwise `(threshold[rating - 3] * max_score)` as
  int + 1). `star_rating` (`FUN_0011ca28`) now routes through `FUN_0011c558` with the
  `[base, 2.0, 2.8]` threshold table.
- **Sustain tick progress and player note/star slot helpers** from `FUN_00111448`
  (`window_start <= note_ms < window_end`), `FUN_00112280` (sustain tick callback: award
  proportional delta, run release summary when complete; now used by the game sustain
  loop), `FUN_00111810` (bound-note sustain progress tick or reset), `FUN_00111890`
  (player/star slot setter), `FUN_001118b8` (stop star power + stop counter, wired into
  star-power depletion) and `FUN_00112628` (clear active note, sustain release summary,
  reset star-phrase transition state; wired into chart reset). `gh_stat` 21..24 expose
  star_gem_hits, gem_phrase_starts, star_phrase_awards and star_stops.

`game.blood` calls these translated helpers instead of duplicated inline approximations.

- **Audio mixer config** from `FUN_00237b50` / `beatmatcher.dtb` and `sound.dtb` is ported as
  `AudioMixConfig` and `SoundConfig`: multiplayer scale 0.33 / attenuation -1.5 dB,
  multiplayer common -1.5 dB, background -5 dB, practice -7.5 dB, unplayed -96 dB,
  cue -12 dB, and all `submixes` per-player track masks (`basic`, `easy_single_gem`,
  `easy_combo`, `easy_walk1`, `med_walk1`, `hard_walk1`, `ironman`, `bestsongever`).
  `sound.dtb` adds master -1.5 dB, mono master -4 dB, crowd -2 dB, song-select -6 dB
  attenuation, practice slice/attack/release 3/5/5 ms. The hosts now take master gain from
  `gh_audio_gain` (song-select previews use the -6 dB attenuation) and unplayed guitar
  attenuation mutes the lead stem during misses/overstrums.

- **Options audio settings** from `FUN_0010d9f8`, `FUN_0010da08`, `FUN_0010da28`,
  `FUN_0010da48`, `FUN_0010daa0`, `FUN_0010dad0`, `FUN_0010dbc0`, `FUN_0010dcb0`,
  `FUN_0010de58`, `FUN_0010ded8`, `FUN_0010e998` and the `FUN_0010e3a8` message
  dispatcher are ported as `OptionsState` (`get_lefty`/`set_lefty` player slots,
  band/guitar/fx volume-ladder indices, stereo/pscan/widescreen flags, sync offset,
  `mute_fx`, dirty/apply counters). `get_fx_volume` returns the -96 dB mute floor while
  `mute_fx` is set, and `get_volume_from_idx` uses the 12-step sound.dtb ladder. Both hosts
  now apply the band and guitar option ladder gains (`gh_band_gain`, `gh_guitar_gain`,
  `gh_fx_gain`, with `gh_set_volume_index`/`gh_set_mute_fx` exports); defaults are 0 dB so
  the master/guitar calibration is unchanged.
- **Audio pan/frames and star-power mix helpers** from `FUN_0011cf08`/`FUN_0011db80`
  (`audio_pan_scaled_frames`, `stereo_gain_zero`), and `FUN_0011ef90`/`FUN_0011efc0`/
  `FUN_0011e1e0` (star-power player mix 14/18 readouts defaulting to 1.0 and guarded
  base-gain restore via `FUN_0011eee8`).
- **BeatMatchController mercury/whammy config** from `FUN_002364a8`
  (`GuitarControllerConfig`: disabled gate, held mask, 0xf field, whammy style,
  mercury_switch), `FUN_002366e8` (`guitar_controller_whammy_value`: style 0 reads axis X
  and style 1 negates axis Y, clamping positive excursions to 0) and `FUN_00236658`
  release-all bit iteration (`switch_bank_release_all_each`).
- **MasterAudio track selection and presence latch** from `FUN_002357c0`
  (`AudioTrackSelection`: bounds check 0..track_count-1, old-track disable/new-track
  enable, two observer notifications, optional extra widget update), `FUN_00235ce8`/
  `FUN_00235d60` (`AudioPresentLatch`: present = device_ready || forced, notify only on
  transitions), and `FUN_002381a0`/`FUN_00238210` play_tracks config
  (`MasterAudioTracksConfig`: legacy `play_tracks` key blocks new-style `tracks` loading;
  otherwise `focus`/`cores`/`methods`/track counts are loaded), plus `FUN_00238a60`
  active-core count excluding focus and `FUN_00238ac0` method-index clamping.

The Blood port already uses these values for HOPO threshold (170 ms), hit window (±100 ms),
error grades (30/70 ms), star-power thresholds (0.25 phrase / 0.5 ready / 8 s deploy), combo
multipliers (10/20/30) and sustain tick scoring (25 ticks per beat stored per note, 1 point per
tick per held note scaled by combo and star power; releasing the fret stops the remaining ticks).
Star ratings now follow decompiled `FUN_0011ca28`: score >= 2.8 × base score => 5 stars,
>= 2.0 × base => 4 stars, otherwise 3 stars (base score = sum of 50-point note heads plus 1 point
per sustain tick); failed songs show 0 stars.

- **Sustain/held-note scoring state machine** from `FUN_00236438` (fret-mask chord
  count), `FUN_0012a0c0`/`FUN_0012a0e0` (bind held note, tail points = tail ticks *
  chord size), `FUN_0012a148`/`FUN_0012a150` (bound/finished checks),
  `FUN_0012a168` (proportional award: clamp(elapsed/duration), round half away from
  zero, delta from previous target), `FUN_0012a240` (head-inclusive completion
  fraction) and `FUN_0012a298` (raw sustain fraction). `game.blood` now drives the
  sustain loop from `SustainScore`, replacing per-frame floor rounding; verified in
  WASM on song 0 easy note 0 (tail 6): score 50 after hit -> 53 mid-sustain -> 56 at
  end.
- **Beatmatcher controller config, type mapping and chart timing search**:
  `FUN_002478d0` maps `guitar`/`lefty_guitar`/`hx_guitar_xbox` controller kinds
  to the guitar family and everything else to joypad; `FUN_002480d0`/`FUN_0024d3d0`
  defaults are `slop=100 ms`, `cheat_error=0` (abs stored separately),
  `pitch_bend_range=1`, `ms_to_full_pitch_bend=1000`, initial `pitch_bend=-1.0`,
  floor `-10000.0`, base `60.0`. `FUN_0024d2d0` (`chart_note_time_ms`),
  `FUN_0024d258` (`chart_lower_bound_note`) and `FUN_0024d198`
  (`chart_nearest_note`; ties choose the earlier event) are ported and tested.
  `ghost_note_pass` now starts rendering from the `chart_lower_bound_note` position
  for `time-100ms` instead of scanning from note 0, and hit/HOPO/miss windows use
  `controller_slop_ms()` instead of hard-coded 100.
- **Track update helpers** from `FUN_0015bc88` (30 Hz normal / 20 Hz multiplayer
  tick rate; scroll per tick `(horizon_y - remove_y) * 1.01 / tick_rate` =
  4.208333 / 6.3125 for the shipped config), `DAT_003f836c` (`0.03`, ms to 30 fps
  animation frame), and `FUN_0015ca38`/`FUN_0015e4f8` (lane gem rotation
  `(lane - 2) * 12 deg`, ±24 degrees at the outer lanes).
- **Crowd / rock-meter config and update** from `scoring.dtb`
  `default_config.crowd` and `coop_config.crowd` loaded by `FUN_00124988`:
  per-difficulty `note_weight` (0.02/0.01/0.008/0.008; coop
  0.01/0.005/0.004/0.004), `range` (0.5..0.9 easy/medium, 0.6..0.9 hard,
  0.65..0.9 expert; coop 0.5/0.55/0.65/0.7..0.9), `free_ride` (0.2/0.1/0/0),
  `warning_level` 0.15 and `lose_level` 0.01. `CrowdMeter` ports
  `FUN_00124cb0` (start at 50%), `FUN_00124e40` (set clamp + raw mapping),
  `FUN_00124ce0` (blended raw update, range normalization, free-ride and
  fail-hysteresis early returns), and `FUN_00124e18` (danger test). The live
  gameplay path now stores `CrowdMeter` in `Game`: each hit calls the translated
  update toward raw 1.0, each miss toward raw 0.0 with the difficulty's
  `note_weight` and song-progress free-ride guard, the normalized level drives
  the rock meter/health display, and `FUN_00124e18` (`level < lose_level`) drives
  song failure.
- **MiloTrack update path** from `FUN_00152490` (effective speed
  `track_speed * 0.06`), `FUN_001524c8`/`FUN_001524f8` (lane world offsets
  `(lane-2)*4`, lefty flip `4-lane`), `FUN_001564f8` (scroll cursor
  `time_ms * speed_scale`, event spawn/retire thresholds `cursor + horizon_y`
  and `cursor + remove_y`, nowbar blend step `±0.1` clamped 0..1) and
  `FUN_00155d58`/`FUN_00152658` (`horizon_y`/`remove_y`/`nowbar_tail_clip`
  track clip config). The Blood `lane_edges` projection now derives lane centres
  and lane width from `track_lane_offset` and `track_width / 5` instead of
  hard-coded lane fractions.
- **Beatmatcher chord fret-press accumulation** from `FUN_0024dfd8`/
  `FUN_0024e258`/`FUN_0024e440`: `ChordPressState` holds the pending note,
  pressed mask/lane and deadline; single-fret notes accept on exact lowest-fret
  match, chords accumulate lanes until the note mask is complete, and lanes
  outside the mask reject and reset the pending state.
- **Beatmatcher parser/watcher construction, track mapping and timeline bodies**
  from `FUN_00245030` (`BeatmatcherConfig`: watcher `ignore_durations`, parser
  `num_slots`/`phrase_slot`/`player_slot`, `track_mapping`,
  `drum_style_instruments`/`vocal_style_instruments`, plus
  `FUN_00243d78` parser `hopo_threshold`), `FUN_002440a8`/`FUN_002446c0`
  listener-vector appends, `FUN_00244720`/`FUN_00244728` field setters,
  `FUN_00244bf8`/`FUN_00244de8` track field/index lookup, `FUN_00244c98`
  slot-mapping prune, `FUN_002443a0` mapping resize, and
  `FUN_00244e38`/`FUN_00244ec0`/`FUN_00244f48` track style selection
  (`drum`/`bass` names at 0x438f18/0x438f20). `FUN_00244108`/`FUN_00244738`
  event insertion/cloning, `FUN_00244218` pending-event processing and the
  `FUN_00240848` timeline resolver are ported as `ParserCoreState`/
  `ParserTimeline` with the vector+bitset duplicate/append/clear bodies from
  `FUN_0024bc20`/`FUN_0024f090`/`FUN_0024b350`/`FUN_0024e880`/`FUN_0024e698`;
  `FUN_0024e5c8` event records and `FUN_0024e668` slot-state init are included.
- **Beatmatcher event slots, parser MIDI state machine, controller proxy and
  runtime note controller** from `FUN_002402e0`/`00240348`/`00240350`/`00240360`/
  `002403a0`/`002403e0`/`00240820` event slots, `FUN_00241668`/`00241d08`/
  `00241db8`/`00241dd0`/`00241e58`/`00241ee0`/`00242018`/`00242170` parser
  records, `FUN_00243278`..`00243700` interval/pair/range-mask/event-clone
  helpers, and the `FUN_002455f8`..`00247370` parser MIDI note-on/off state
  machine (`ParserMidiRuntime`: slot mapping, phrase-slot timing, player-slot
  flags, special high/low note ranges, mode-1/mode-2 note events, record
  consumption and pending note flushes). The controller proxy
  (`FUN_002479e0` factory, `FUN_00247ba8`/`00247c08`/`00247cb0`/`00247cd0`
  rebuild with 20-field state snapshot/restore `FUN_002482f0`/`00248398`,
  binding/listener methods `FUN_00247df0`..`00248440`) and runtime note
  controller (`FUN_002484b0` update, `FUN_00248528` resync, `FUN_002485c0`/
  `00248658` cutoff changes, `FUN_00248848`/`00248880` active flags,
  `FUN_002488a0` activation, `FUN_002489d0` scan, `FUN_00248c10`/`00248c50`
  hold expiry/lookahead, `FUN_00248d58` retire, `FUN_00248e08` sustain pitch,
  `FUN_00249058`/`00249088`/`002490d0`/`002491e0`..`00249be0` note/event
  helpers) are ported as `BeatRuntimeState` plus `BeatRuntimeNote`. The
  guitar/note action bodies `FUN_0024adf0`/`0024d0c0`/`0024d4e8`/`0024d7f8`,
  the parser container/nested-table bodies `FUN_0024b130`..`0024d010`, and the
  oscillator/record helpers `FUN_00249d00`..`00249ee8` are also included.
  `Game` now carries `beat_runtime` populated from the first 16 chart notes in
  `start_chart`, updated each frame in `update_play`, and exposed through
  `gh_stat` 51..55 (runtime event total, pitch events, pending note, scan
  cursor, first active flag).
- **Beatmatcher note timing and guitar/chord controller bodies**: `FUN_002487d0`
  timing window, `FUN_00248738` nearest-note advance, `FUN_0024d2e8` next-note
  time (+4000 ms fallback), `FUN_0024df00` parsed HOPO predicate,
  `FUN_0024d3d0`/`FUN_0024e458` guitar/base controller defaults,
  `FUN_0024d4b0` reset, `FUN_0024d9c8`/`FUN_0024d9e8` active-note setters,
  `FUN_0024da68` clear, `FUN_00248f50` pending fret scan,
  `FUN_0024d860`/`FUN_0024d908` fret press/release handlers, `FUN_0024de18`
  timeout, `FUN_0024de88` sustain end check, `FUN_0024dbf0` strum decision,
  `FUN_0024df60` chord controller constructor (50 ms chord window),
  `FUN_0024e2f0` lane release check, `FUN_0024e3d8` chord timeout and
  `FUN_0024e498`/`FUN_0024e588` sustain-sound start/stop state.
  `game.blood` now keeps a `guitar` controller state (initialized via
  `guitar_controller_defaults`, driven by fret press/release edges and
  `guitar_held_note_timeout`, exposed through `gh_stat` 21-24) and uses
  `beat_note_in_window` for strum/HOPO timing plus the parser config
  `hopo_threshold`.
- **Beatmatcher chord note selection** from `FUN_0024acb0`: exact lowest-fret
  match first, then nearest-lane fallback (restricted to inactive notes when
  any note in the range is inactive), with range/count clamping.
- **Star-power player audio/state setters** from `FUN_0011db90`,
  `FUN_0011ef18`, `FUN_0011ef78`, `FUN_0011f000`, `FUN_0011f018`,
  `FUN_0011f030`: stereo gain write/clamp [0,1], player-exists-guarded whammy
  capture and field setters, and phrase transition state reset.
- **Sustain release summary and held-note pitch timing** from `FUN_00112348`
  (sustain fraction, head-inclusive completion, early-release threshold 0.1;
  wired into the sustain release path) and `FUN_0024da20` (base pitch offset
  and time offset).
- **Beatmatcher whammy star-power gate** from `FUN_00111d88`/`FUN_00112990`:
  `WhammyState`/`whammy_step` reads the active sustain held type (2 or 3),
  requires sustain + whammy-enabled flags, detects pitch-movement speed above
  `whammy_speed`, records the peak timestamp, and holds active within
  `whammy_timeout` of the last peak (otherwise disabled).
- **Beatmatcher phrase interval lookup and hit feedback** from `FUN_0024a110`
  (`PhraseInterval` + `phrase_interval_lookup`, lower-bound by end-note with
  `note_index < end_note` guard), `FUN_00112208` (`hit_feedback_points =
  points.head * chord_size`, now used for the in-game hit popup while actual
  scoring still applies the streak/SP multiplier), `FUN_001129a0`
  (`score_percent`) and `FUN_00112a68` (`time_ratio`).
- **Beatmatcher held-note fret handling** from `FUN_0024da68`/
  `FUN_0024da80`: `HeldNoteState` tracks the active note, timeout, last chord
  strum time, flag-8 callback and accepted/rejected counters;
  `held_note_handle_fret` returns ACCEPT (recording chord strum time and flag-8
  pass), REJECT on a mismatched pressed fret (clearing the active note), or NONE
  when inactive/timed out/released without a press. Wired into `game.try_hopo`
  via `PlayerMatcher.held_note`.
- **MiloTrack animated mesh / recycle helpers** from `FUN_00160498`/
  `FUN_001604f8`/`FUN_00160558`/`FUN_00160468` and `FUN_0015ef00`:
  `TrackAnimState` latches start time on start and computes
  `0.03 * (time - start_ms)` while active, `select_binary_variant` picks the
  mesh slot, and `track_mesh_should_recycle` tests a non-zero per-lane frame
  threshold against the current animation frame.
- **Beatmatcher raw event conversion and instrument groups** from
  `FUN_002363b8` (`convert_raw_midi_event`: start/end, quantized short from raw
  float, duration, status, flag bits 8/9 from raw flags, tail) and `FUN_00235f58`
  (`instrument_group`: drum -> 0, guitar/rhythm -> 1, vocals -> 2, other -> 3).
- **Beatmatcher MIDI event queue helpers** from `FUN_00240630`/`FUN_00240670`/
  `FUN_002406e8`/`FUN_00240770`/`FUN_002407c8`: `MidiEventQueue` stores
  `(start, kind, end, resolved=-1)` records, appends up to capacity, clears, finds
  the first event by effective value (`resolved` if set else `start`), and finds
  the nth event matching a kind.
- **MiloTrack lane-view update** from `FUN_0015d088`/`FUN_0015f228`/
  `FUN_0015f280`/`FUN_0015f620`: `poly_view_variant` chooses view variant 2 for
  active notes / 1 special / 0 normal; `lane_views_apply_note` commits note
  value/source/extra/handle to lanes in the fret mask and clears handles for
  lanes outside the mask when the cached value differs. The translated
  `track_nowbar_step` now drives a `Game.nowbar` fade state each tick during
  play/pause and adds a subtle hit-line halo.
- **Beatmatcher MIDI note pairing** from `FUN_0023fdf0`/`FUN_0023fb50`:
  `MidiNoteTracker` keeps 128 active note-on start ticks (-1 when idle),
  accepts `0x9n` note-on when idle, rejects double note-on without overwriting,
  pairs `0x8n` note-off with the stored start tick and rejects stray note-off,
  and resets all slots to -1.
- **beatmatch_controller.dtb pad slot tables**: `pad_slot_joypad`,
  `pad_slot_lefty`, `pad_slot_guitar`, `pad_slot_guitar_xbox`,
  `pad_force_mercury_button = kPad_Select` and
  `pad_uses_dpad_for_navigation = FALSE`, with PlayStation button constants
  (`PAD_L2`..`PAD_RSTICK_UP`).
- **Controller switch-bank state machine** from `FUN_00236658`/`FUN_00236a18`/
  `FUN_00236b70`: `SwitchBank` maps physical controller bits through a
  5-entry switch map, emits logical `(new_mask, pressed, released)` deltas,
  supports release-all and reports the highest held switch index. Wired into
  `PlayerMatcher.fret_switches` so `matcher_update_frets` now derives fret
  press/release events through the switch bank. `FUN_0010f3e8`/`FUN_0010f450`
  song progress fraction (clamped at 1.0) and percentage helpers are also
  ported and used by the crowd-update progress calculation.
- **Beatmatcher fret/chord acceptance** from `FUN_00248f50`/`FUN_0024acb0`
  (lowest set fret scan), `FUN_0024da80` (single-fret notes accept when the
  pressed fret equals the note's lowest fret; chords/releases require held mask
  equality; timeout when `deadline <= now`) and `chord_fret_count`. Wired into
  the Blood HOPO/fret-press path (`game.try_hopo` now resolves the pressed lane
  and calls `beat_note_accepts_fret`).
- **MiloTrack note render / animation helpers**: `FUN_0024a5d0` note-tail layout
  (now wired into `ghost_note_pass`: note head centre and tail span use
  `track_note_tail_bounds`, 200 units/s and 5-unit pad mapped to the
  horizon..hit-line screen span, including the 1-unit next-note cap and 1-unit
  minimum thickness)
  (`200` track units/second, `5` top pad, minimum thickness `1`, next-note gap
  `1`, strike offset `12`, nowbar offset `2`); `FUN_00249d60` sine oscillator
  (`dt * 2π / period`, `>1000 ms` gap reset, first-sample `-99999` reset, phase
  wrap at `2π`, output `sin(phase) * amplitude + 1`); and
  `FUN_0015f228`/`FUN_0015f280`/`FUN_0015f2c0` `LaneViewCache` for per-lane
  handle/source/value/extra state with change-only commits and handle invalidation.
- **sound.dtb practice-mode / options config**: `PracticeConfig` carries
  `default_speeds = [100, 90, 80, 60]` percent, pitch-correct
  `slice_frames = 3`, `attack_ms = 5`, `release_ms = 5`, non-linear
  attack/release, and song-select `loop_forever = TRUE` / `fade_rate = 1.0`;
  `options_slider_db` reproduces the 12-step volume ladder
  `[-96, -28, -24, -20, -16, -12, -10, -8, -6, -4, -2, 0]`.
- **MiloTrack beat grid, scheduler and visual helpers**:
  `FUN_0015d620` (`beat_clock_phase`: tick 240 -> 1, beat > 0 -> 2, bar start -> 3),
  `FUN_0015d650` (`beat_clock_step` with shipped `480` ticks/beat, `240` step,
  beat/bar wrap), `FUN_0015d6d0` (`beat_clock_sync_signature`),
  `FUN_0015d738` (`beat_clock_beats_per_bar`), `FUN_0015f758`
  (`TrackBurnConfig` whammy/bonus/normal = 10/20/0), `FUN_0015f940`
  (`track_view_select` 3-value selector), `FUN_0015ba80`
  (`track_apply_visual_params` 12-float copy to 7 destinations),
  `FUN_0015e1c8`/`FUN_0015e1f8` (`track_lane_state_code` 2-bit flag combine),
  `FUN_0015e128` (`lane_view_animation_frame` = ticks / 480), full `FUN_0015ef00`
  per-lane animation/recycle loop, `FUN_0015ca38` combo2 model angle
  (`track_combo2_model_angle_rad`), `FUN_0024a328` (`phrase_window_end` clamp).
- **MiloTrack track event queue** from `FUN_00152930` (append event at
  `time * speed_scale` with resource id), `FUN_00152d38` (resource lookup),
  `FUN_00152b58` (cull expired active callbacks), `FUN_00152c30` (retire first
  active event), `FUN_00152ca8` (activate next pending event), `FUN_001529f0`
  (update loop: cull, activate within `cursor + activate_offset`, notify active
  callbacks with elapsed time) and `FUN_00152d68` (retire all and lower-bound
  jump to `time * speed_scale + cull_offset`). `Game` now keeps the bucket and
  beat grid across updates; `gh_stat` 21..31 exposes bar/beat/phase/ticks/sig
  index and scheduler counters. The live highway uses the beat phase for lane
  pulse intensity, the lane-state code for HOPO note tint and the burn config
  for star-power glow alpha.
- **Menu/meta providers, modes.dtb and statistics**: `FUN_00117d10`/`FUN_00117d68`
  song-header grouping, `FUN_00118300`/`FUN_00118338` provider list access/search,
  `FUN_00118408`/`FUN_001184d0` track instrument lookup, `FUN_00118558` song-provider
  message dispatch (get_text, store mode, quickplay, symbols, list length, headers,
  instruments, init_data), `FUN_00118a78`/`FUN_00118a90`/`FUN_00118b98`/`FUN_00118bc8`/
  `FUN_00118c70`/`FUN_00118e40` venue provider, `FUN_0011a168`/`FUN_0011a2b0`/
  `FUN_0011a800`/`FUN_0011a830`/`FUN_0011a8b8`/`FUN_0011a9a8`/`FUN_0011aa88` character and
  store-skin providers, `FUN_00119f88`/`FUN_00119fb8`/`FUN_00119fd0` skin/guitar mapping and
  ownership filtering, `FUN_0011b5b8`/`FUN_0011b920`/`FUN_0011b950`/`FUN_0011b970`/
  `FUN_0011ba20`/`FUN_0011ba40`/`FUN_0011bab0`/`FUN_0011bba8` practice section provider,
  `FUN_0011c558`/`FUN_0011c670` star-rating thresholds, `FUN_0011f140`/`FUN_0011f198`/
  `FUN_0011f218`/`FUN_0011f268` per-song streak/statistics state, and `FUN_00128618`
  modes.dtb defaults/per-mode overrides (`attract`, `practice`, `quickplay`, `career`,
  `multi_vs`, `multi_fo`, `multi_coop`, `tutorial`). The menu now draws the current venue
  stage index from the ported header/venue provider, results use the ported star-threshold
  functions and show the 4/5-star score thresholds, gameplay updates the ported statistics
  state on hits/misses/streak breaks, and the modes config drives song-mode setup/star-power
  gating (the reconstructed screens still do not implement practice or shop flows).
- **Track graphics/scroll config** from `track_graphics.dtb` as loaded by `FUN_0014fa70`,
  `FUN_00150db8`, `FUN_00150f58`, `FUN_001595b8`, `FUN_00159dc0`, `FUN_0015f758` is ported
  into `TrackGraphicsConfig`: `track_width=20`, `horizon_y=110`, `remove_y=-15`,
  difficulty `track_speed` 1.0/1.0/1.4/1.4, `alpha_dist=40`, camera near/far 50/200,
  `cam_z_end=0.1`, `init_gems=25`, `init_tails=16`, multiplayer offset 8.85 / scale 0.85,
  dual-perspective scale 0.76, gem fps 30, tail glow 1.5/0.7, combo2 angle 12, burn
  values 0/10/20. The Blood track renderer now uses the original horizon position and
  scroll-speed look-ahead (Hard/Expert notes scroll 1.4x faster, look-ahead 1285 ms vs 1800 ms)
  and clips notes at the horizon.
- **Track/Milo/geometry/animation range 0x14f000-0x1fffff** was extended with 103 more
  direct translations (coverage `365` referenced functions via `tools/port_status.py`):
  track reference getters/setters and range test (`FUN_00151080`, `00151700`/`00151710`,
  `00152440`, `00152478`..`001524c0`, `00152610`/`00152630`..`00152648`), view ratio and
  projection helpers (`FUN_00154b58`, `00154fb0`), note-event visual/fade span and state flags
  (`FUN_00157738`, `00157868`, `00157bc0`/`00157c20`/`00157c80`, `00157db8`, `00157de0`,
  `00158b58`), track mode transitions (`FUN_00158c10`/`00158c88`/`00158d48`), transform copy
  and lane mesh view clear/clip lookup (`FUN_00158d90`, `0015d008`, `0015d490`, `0015d4f8`),
  lane placement (`FUN_0015e4f8` angle/offset/cos/sin), visual bindings/selection/elements
  (`FUN_0015f620`, `0015f6b0`, `0015f900`/`0015f920`, `0015f998`, `00160288`, `00160458`,
  `00160b20` camera synchronisation, `00160d18` aspect FOV, `00153e68` panel frame), plus
  character/skeleton/pose/driver helpers (`FUN_00167808`, `00167d68`, `00167d90`, `00169530`,
  `00171088`, `00171d10`/`00171d48`/`00171d80`/`00171ec0`, `00180e40`, `001862e0`, `00187248`,
  `001872c0`, `00188638`/`00188670`, `00189520`, `0018a448`, `001906e0`, `001936e8`/`001937b0`,
  `00196488`, `001964f0`/`00196518`/`00196568`/`00196588`, `0016cd38`/`0016cd68`/`0016cd98`),
  Rnd geometry/particle/color/fixed-point/key-block helpers (`FUN_001a5a98`, `001a5e20`,
  `001ad0b0`, `001ae378`, `001ae3a8`, `001ae3b8`, `001c8af8`, `001c8b48`, `001c8be0`,
  `001c9f18`, `001ca1e8`, `001cdce0`/`001cdd00`, `001cf3b8`/`001cf408`, `001d0510`,
  `001d15e8`, `001d26d0`, `001d2f90`, `001d6c18`, `001d91c8`, `001dc2b8`, `001dc2f8`,
  `001e2290`/`001e22b8`/`001e22e0`, `001f0f18`/`001f0f90`, `001f1028`, `001f4758`/`001f4798`,
  `001f97f8`, `001fce50`). The live highway lane centres now call
  `track_lane_render_x` (`FUN_00154fb0`/`001524c8`) and lane strips apply the
  `FUN_0015e4f8` rotation cos factor. Smoke checks cover WASM note/sustain/HOPO play
  (song 0 Medium at 5123/5445/5768/5929) and native xvfb rendering.

- **Range `0x122000`-`0x14efff` menu/scoring/runtime helpers**: translated the
  versus-spread grade (`FUN_00144ff8`), profile-name character validation
  (`FUN_00134ca8`), bitset mutation (`FUN_001367a0`), percent max/min scan
  (`FUN_0013eab0`), crowd warning threshold (`FUN_00124df0`), fade state
  (`FUN_00125818`/`FUN_001258c0`/`FUN_001258f8`), resource/panel flags and
  activation state (`FUN_0013fad0`, `FUN_0013fd20`, `FUN_0014ce98`/`FUN_0014d800`),
  panel/player broadcasting (`FUN_00122310`/`FUN_001223b0`/`FUN_00122458`/
  `FUN_001224f0`/`FUN_00122590`/`FUN_00122598`, `FUN_0012c210`/`FUN_0012c340`),
  profile slot bookkeeping (`FUN_0012d208`/`FUN_0012d3a8`/`FUN_0012d3c0`/
  `FUN_0012d320`/`FUN_0013afb0`/`FUN_0012e390`/`FUN_0012e5b0`/`FUN_0012e5c8`/
  `FUN_0012f500`/`FUN_0012f690`/`FUN_0012f6c8`), scoring points config and event
  accumulation (`FUN_0012a2b8`/`FUN_0012a2f8`/`FUN_0012a300`/`FUN_0012a3f8`/
  `FUN_0012a4a8`/`FUN_0012a4e8`/`FUN_0012a500`), the menu progress/status
  record and accessors (`FUN_00140950`, `FUN_001409e8`, `FUN_00140a00`,
  `FUN_00140a30`, `FUN_00140a50`, `FUN_00140a90`, `FUN_00131c00`, `FUN_00131d08`,
  `FUN_00131ce0`, `FUN_00131d30`, `FUN_001322a0`, `FUN_00132428`, `FUN_00132a30`,
  `FUN_00132de8`, `FUN_00132e08`, `FUN_00133860`, `FUN_00133888`, `FUN_001338b0`,
  `FUN_001338d8`, `FUN_001338f8`, `FUN_00133d08`), frame-timing histogram stats
  (`FUN_0014e938`/`FUN_0014e970`/`FUN_0014eb50`), five-slot ready flags
  (`FUN_0014e338`/`FUN_0014e4f8`), and small selection/flag helpers
  (`FUN_001407b0`, `FUN_00140888`, `FUN_00141330`/`FUN_00141348`, `FUN_00141730`,
  `FUN_0013a1b8`, `FUN_0013dce8`, `FUN_00140f38`, `FUN_00144488`, `FUN_00149468`,
  `FUN_0014c928`, `FUN_0014cc38`/`FUN_0014cc00`).
  `game.blood` now uses the scoring points config for hit/base scoring and the
  crowd warning threshold for the HUD "LOW ROCK!" indicator and `gh_stat` 51.

- **0x114000-0x122000 helper batch**: translated the scoring singleton getter/installer
  (`FUN_0011bf80`/`FUN_0011bfd8`), star-rating difficulty-row scan and symbol/threshold
  wrappers (`FUN_0011c4c8`/`FUN_0011c5f8`/`FUN_0011c728`/`FUN_0011c798`/`FUN_0011c808`),
  character/symbol table lookup and provider messages (`FUN_00114030`/`FUN_00114160`/
  `FUN_00114380`/`FUN_00114410`/`FUN_001144a0`/`FUN_001144e0`), autoplay option handler
  (`FUN_00114c30`), matcher runtime/lookup/auto-play/whammy/sustain wrappers
  (`FUN_00115af0`/`FUN_00115b50`/`FUN_00116948`/`FUN_00116b90`/`FUN_00116bb8`/
  `FUN_00116f28`/`FUN_00116fd8`/`FUN_00117018`/`FUN_00117060`/`FUN_00117080`),
  star-power interval vectors, gem-flag batch computation, field setters, stopwatch and
  camera-cut reset (`FUN_0011d4c8`/`FUN_0011d7f0`/`FUN_0011d850`/`FUN_0011dc88`/
  `FUN_0011e1d8`/`FUN_0011ea40`/`FUN_0011f3f0`/`FUN_0011f608`), camera-shot record/latch/
  interpolation/queue dispatch (`FUN_0011fc48`/`FUN_00120578`/`FUN_00120a00`/
  `FUN_00120e48`/`FUN_00120e98`), sound.dtb practice pitch envelope loader (`FUN_00121378`),
  and player-group ready/reset/release-tick state (`FUN_00121798`/`FUN_00121830`/`FUN_00121ce0`),
  plus the shared static refcount release thunk pattern (`FUN_00115bf0`, `FUN_001160c0`,
  `FUN_00116110`, `FUN_00116728`, `FUN_001169e8`, `FUN_00116bd8`, `FUN_00116d80`,
  `FUN_0011dc90`, `FUN_0011dce0`, `FUN_0011e218`, `FUN_0011e268`, `FUN_0011e778`,
  `FUN_0011ea60`, `FUN_0011eab0`, `FUN_001218d8`, `FUN_00121dd8`, `FUN_00121e28`).
  Results star display now routes through the difficulty-row helpers, and `Game` carries
  the practice pitch tuning (`gh_stat` 51-55) and player-group runtime state (`gh_stat` 56).

- **0x220000-0x23efff SynthEE/MasterAudio/controller helpers** (`FUN_00221d10`/
  `FUN_00221d78`/`FUN_00221dd0` WaitSeq timer, `FUN_00222d38` asin-based atan2,
  `FUN_0022b7c0` semitone ratio, `FUN_0022b7f0`/`FUN_0022b810` fixed-12 sample
  conversions, `FUN_0022c038` buffer-size modes, `FUN_0022bcb0` PAL/NTSC stream
  config sizes, `FUN_0022cdb8`/`FUN_0022cf80`/`FUN_0022d160` dB->PCM16/PCM7 volume
  conversion, `FUN_0022de30` 4096-frame mic buffer cap, `FUN_0022e8f8` stream volume
  clamp, `FUN_0022fe98`/`FUN_00230750` rounded ms conversions, `FUN_002305f8`
  pitch-bend clamp/delta, `FUN_002306e0`/`FUN_00232c08`/`FUN_00232c50`/`FUN_00233228`/
  `FUN_00233270` offset<->ms conversions, `FUN_00233198` per-voice offset,
  `FUN_002333a8` pitch-bend display hysteresis, `FUN_002315a8`/`FUN_00231af0`
  aligned/DMA sizing, `FUN_00231eb8` voice timing sum, `FUN_00232b58` buffer offset,
  `FUN_0022d9b8`/`FUN_0022da28` stream position/ready predicates) are ported with
  Blood tests. `beat_ticks_to_beats` (`FUN_0023e3a8`) drives a new `Game.beat_position`
  exposed as `gh_stat` 51 (milli-beats) and `window.__gh.beatPos`.
- **0x23xxxx MasterAudio/event/controller helpers** (`FUN_00235688` throttle,
  `FUN_00235a58` note pitch ratio, `FUN_00235ea0`/`FUN_00235ec8` mask/popcount,
  `FUN_00235f20` decimal digit parse, `FUN_00236fb8`/`FUN_00237470` negative-axis
  clamp now used by `guitar_controller_whammy_value`, `FUN_002362d0`/`FUN_00236300`/
  `FUN_00236348` sorted timeline cursor, `FUN_002392a0` event pan step interpolation,
  `FUN_0023a9d8`/`FUN_0023aa28`/`FUN_0023a968`/`FUN_0023aae0` audio event gain and
  stop matching, `FUN_0023a710` gate state, `FUN_0023bd50` event has-next,
  `FUN_0023c120`/`FUN_0023c2e8` packed bitset condition, `FUN_0023cf30` bracket
  token copy) are ported and unit-tested. The mixed-block MIDI note/beat timeline
  (`FUN_0023d790`/`0023def8`/`0023efa0`) and remaining engine object/vtable
  serialization wrappers around `SynthEE` streams are still unimplemented.

- **Performer/Player runtime, HUD and score feedback (0x100000-0x113fff batch)**:
  soft-float single-precision helpers `FUN_00100fa8` / `FUN_00100e98` / `FUN_00101068`
  (unpack, round-half-to-even pack, float-bits-to-int truncation); HUD/Performer message
  state and player selection (`FUN_0010d2e0`, `FUN_0010d148`, `FUN_0010d1b8`);
  Performer score/streak/percent/crowd/star helpers (`FUN_0010f0a8`, `0f170`, `0f1a0`,
  `0f208`, `0f228`, `0f318`, `0f360`, `0f480`, `0f4e0`, `0f800`, `0f888`, `0f910`, `0f9b0`,
  `0f9e8`, `0fa98`, `0fc30`, `0fc58`, `0fc78`, `0fd58`, `0fe30`); note hit/miss/end and
  sustain/big-note paths (`FUN_00110e10`, `110e78`, `1110d8`, `1111d0`, `111320`, `111358`,
  `111cd8`, `111ce0`, `112118`, `112138`, `112158`); competitive/crowd/star HUD state
  (`FUN_00112670`, `1127e8`, `112890`, `112930`, `112990`, `112a28`, `112c30`, `1131a0`,
  `113c18`/`c70`/`c78`/`d20`/`d28`/`d30`/`dd8`/`f78`, plus shared message-release bodies).
  The live gameplay path now maintains `PlayerRuntime` (sync offset, hit/end counters,
  HUD score/percent inputs, star-power bridge) exposed through `gh_stat` 51..64; the
  `FUN_001131a0` HUD dispatcher covers numeric queries and star-power setters, while
  string formatting (`sp_phrases` `%d/%d`) is returned as operands and `FUN_00111940`
  shared-meter strum gating / the full `FUN_0010fe90` Performer dispatcher remain
  approximated. The assigned 0x100000-0x113fff range has 106/343 functions referenced.

## Remaining full-port work

A complete instruction-level port is a large multi-stage effort:

1. Build a named-function map for `SLES_544.42` (match DTA keys / engine class names / RTTI-less MIPS
   patterns, annotate scoring, beatmatcher, GameGem, StarPower, BandScoreDisplay, etc.).
2. Export all decompiled functions and data structures; port the gameplay/audio/track systems
   module-by-module to Blood, keeping original update order and constants.
3. Replace the current reconstructed logic with the ported equivalents, validating against the
   game's extracted data and, where possible, emulator traces.
