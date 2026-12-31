# Translation notes

Written while the translation was under way, so some notes are older than the game is now. For what is missing
today, see the known gaps in HANDOVER.md.

- Additional 0x114000-0x122000 helpers are ported and unit-tested: scoring singleton and
  star-rating difficulty-row/threshold wrappers (`FUN_0011bf80`/`FUN_0011bfd8`/`FUN_0011c4c8`/
  `FUN_0011c5f8`/`FUN_0011c728`/`FUN_0011c798`/`FUN_0011c808`), character/symbol table
  lookup + provider difficulty/track messages + autoplay option (`FUN_00114030`/`FUN_00114160`/
  `FUN_00114380`/`FUN_00114410`/`FUN_001144a0`/`FUN_001144e0`/`FUN_00114c30`), matcher
  runtime auto-play/whammy/lookup/sustain wrappers (`FUN_00115af0`/`FUN_00115b50`/
  `FUN_00116948`/`FUN_00116b90`/`FUN_00116bb8`/`FUN_00116f28`/`FUN_00116fd8`/`FUN_00117018`/
  `FUN_00117060`/`FUN_00117080`), star-power interval/gem-flag/setter/stopwatch/camera-cache
  helpers (`FUN_0011d4c8`/`FUN_0011d7f0`/`FUN_0011d850`/`FUN_0011dc88`/`FUN_0011e1d8`/
  `FUN_0011ea40`/`FUN_0011f3f0`/`FUN_0011f608`), camera-shot record/latch/interpolation/queue
  helpers (`FUN_0011fc48`/`FUN_00120578`/`FUN_00120a00`/`FUN_00120e48`/`FUN_00120e98`), the
  practice pitch envelope loader (`FUN_00121378`), player-group ready/reset/release helpers
  (`FUN_00121798`/`FUN_00121830`/`FUN_00121ce0`) and the shared static refcount release thunk
  family (17 addresses). Results stars use the difficulty-row helpers; `Game` stores the
  practice pitch tuning (`gh_stat` 51-55) and player-group runtime state (`gh_stat` 56).


- Track note rendering starts from the translated beatmatcher lower-bound search
  (`FUN_0024d258`), and hit/HOPO/miss timing uses the translated controller/watcher
  slop config (`FUN_002480d0`). Track tick-rate/scroll and lane-angle helpers from
  `FUN_0015bc88`, `FUN_0015ca38` and `FUN_0015e4f8` are also ported and tested.
- Track highway lane centres/width use the MiloTrack lane offset
  (`FUN_001524f8`, `(lane-2)*4` over `track_width=20`) and the original track
  update helpers (speed scale `*0.06`, scroll cursor, spawn/remove window at
  `cursor + horizon_y` / `cursor + remove_y`, nowbar blend step `±0.1`) are ported
  and unit-tested.
- The MiloTrack beat grid clock (`FUN_0015d620`/`0015d650`/`0015d6d0`/`0015d738`,
  480 ticks/beat, 240-tick step) and track event queue
  (`FUN_00152930`/`00152d38`/`00152b58`/`00152c30`/`00152ca8`/`001529f0`/`00152d68`)
  are ported. `Game` keeps a 64-event beat queue and clock updated during play;
  `gh_stat` 21..31 reports the clock and scheduler counters, and the renderer uses
  the beat phase for lane pulse, the lane state code (`FUN_0015e1c8`/`0015e1f8`)
  for HOPO tint, and `FUN_0015f758` burn config for star-power glow. The port has
  no tempo map, so the gameplay grid uses a fixed 120 BPM (250 ms eighth steps)
  and schedules only the first 64 beat events. Resource handles are modelled as
  numeric ids with counters instead of engine callback objects.
- Controller fret input now runs through the translated switch-bank state machine
  (`FUN_00236a18`/`FUN_00236b70`), and crowd free-ride progress uses the clamped
  `FUN_0010f3e8` song progress fraction.
- Fret-press/HOPO acceptance uses the decompiled single-fret vs chord/release
  predicate (`FUN_0024da80`) and lowest-fret scan (`FUN_0024acb0`).
- Beatmatcher chord fret-press accumulation (`FUN_0024dfd8`/`FUN_0024e258`) tracks partial
  chord presses and exact/fallback chord note selection (`FUN_0024acb0`).
- Beatmatcher parser/watcher construction and track mapping (`FUN_00245030`,
  `FUN_002440a8`/`FUN_002446c0`, `FUN_00244108`/`FUN_00244218`/`FUN_00240848`,
  `FUN_00244738`, `FUN_00244c98`, `FUN_00244de8`, `FUN_00244e38`/`ec0`/`f48`) are
  translated and unit-tested, including vector+bitset duplicate/append/clear operations.
- Beatmatcher event slots, parser MIDI state machine, controller proxy and runtime
  note controller (`FUN_002402e0`..`00243700`, `FUN_002455f8`..`00247370`,
  `FUN_002479e0`..`00249be0`, `FUN_0024adf0`/`0024d0c0`/`0024d4e8`/`0024d7f8`,
  `FUN_0024b130`..`0024d010`) are translated and unit-tested. `Game` keeps a
  `BeatRuntimeState` populated from the chart's first 16 notes, updated per frame by
  the translated `FUN_002484b0` runtime update, and exposes runtime counters through
  `gh_stat` 51..55.
- Beatmatcher note timing and guitar/chord controller bodies (`FUN_002487d0`,
  `FUN_00248738`, `FUN_0024d2e8`, `FUN_0024df00`, `FUN_0024d860`/`d908`, `FUN_0024de18`,
  `FUN_0024dbf0`, `FUN_0024e2f0`, `FUN_0024e3d8`, `FUN_0024e498`/`e588`) are translated;
  the game holds a translated `GuitarControllerState` and uses the translated timing-window
  and parser-config helpers in the live hit/HOPO path.
- Beatmatcher chord note selection (`FUN_0024acb0`) chooses exact lowest-fret matches or
  nearest-lane fallback with inactive-note preference.
- Star-power player stereo gain clamping/state setters and sustain-release summary
  (`FUN_00112348`) are translated; released sustains compute the original early-release
  fraction/completion values.
- Whammy star-power activation gating (`FUN_00111d88`) is translated and unit-tested
  (pitch-speed peak detection plus timeout); the current hosts do not expose an analog
  whammy axis yet. The Performer whammy-energy accumulator (`FUN_00112158`),
  competitive lead latch/doing-badly helpers (`FUN_0011f3f0`, `FUN_00112670`,
  `FUN_001127e8`, `FUN_00112890`) and the `FUN_001131a0` HUD Player dispatcher are
  translated; `Game.runtime`/`sp_state` hold sync offset, hit/end counters, HUD score
  percent inputs and big-note timing state, exposed through `gh_stat` 51..64. Big-note
  windows (`FUN_00110e78`, ±0.2 s) are implemented but the ported chart format has no
  big-note markers yet, and HUD string formatting is represented by operand fields.
- Hit popup points use the translated `FUN_00112208` formula (`points.head * chord size`)
  while score gain keeps the streak/SP multiplier; phrase interval lookup and score/time
  ratio helpers are ported and tested.
- Held-note fret handling (`FUN_0024da80`) tracks the active note, timeout, chord
  strum timestamp and accepted/rejected transitions inside `PlayerMatcher.held_note`.
- MiloTrack animated-mesh start/frame state and per-lane recycle threshold helpers are
  translated and unit-tested.
- The beatmatcher raw MIDI event conversion and instrument channel grouping helpers are
  also translated and unit-tested.
- The beatmatcher MIDI event queue helpers (append/effective-value/nth-kind lookup) are
  translated and unit-tested alongside the note-on/off pairing tracker.
- The track nowbar blend state (`track_nowbar_step`, wired into `Game.nowbar`) fades the
  hit-line halo during gameplay, and the lane-view cache update helper is translated and
  tested.
- The beatmatcher MIDI note-on/off pairing tracker (`FUN_0023fdf0`, `FUN_0023fb50`)
  is translated and unit-tested (double note-on / stray note-off rejection).
- Note-tail rendering uses the translated `FUN_0024a5d0` track-space layout
  (`track_note_tail_bounds`, including next-note cap and minimum thickness) mapped onto the
  highway; beatmatch controller slot mappings are also translated and tested.
- Track note-tail layout (`FUN_0024a5d0`), the sine animation oscillator
  (`FUN_00249d60`) and the five-lane view cache (`FUN_0015f228`/`FUN_0015f280`) are ported
  and unit-tested alongside the MiloTrack update helpers.
- The rock meter uses the translated crowd-meter state machine (`FUN_00124988`,
  `FUN_00124ce0`, `FUN_00124e40`, `FUN_00124e18`) and `scoring.dtb` per-difficulty
  note weights/ranges/free-ride/warning/lose levels: hits nudge raw crowd toward 1.0, misses
  toward 0.0, the normalized range level drives the meter, and dropping below `lose_level`
  fails the song.
- Sustain scoring uses the translated held-note state machine (`FUN_0012a0e0` /
  `FUN_0012a168`): awarded tail points scale proportionally with elapsed hold time and round
  half away from zero, instead of truncating per frame. The game sustain loop now steps
  through the translated `FUN_00112280` tick callback (and `FUN_00111810` progress/reset
  state is ported and tested).
- Star-power phrase capture follows the decompiled star-gem state machine
  (`FUN_0011da68`/`da90`/`dab8` flag bits, `FUN_0011e9e0` gem recording,
  `FUN_0011e2b8` gem hit/complete, `FUN_0011e7c8` phrase miss, `FUN_0011e6a8` note-end /
  explicit phrase-end). Star gem flags are derived per note from the active star phrase
  (first, inside, last), hits/misses feed the extended watcher, and unfinished phrases are
  closed with the explicit `-1` end transition before meter is awarded.
- Star rating uses the translated `FUN_0011c558` threshold scan (with `FUN_0011c670`
  threshold-score helper) over the `[base, 2.0, 2.8]` table. Player star-slot setting
  (`FUN_00111890`), star-power stop/depletion counter (`FUN_001118b8`), note timing window
  (`FUN_00111448`) and active-note/phrase reset (`FUN_00112628`) are translated; chart reset
  and star-power depletion use the ported state helpers, and `gh_stat` 21..24 expose the new
  star-gem counters.
- SynthEE/MasterAudio helper range `0x220000-0x23efff` now has 52 translated
  audio/mixer/controller/config/state functions with Blood tests (dB->PCM 16/7-bit
  conversions, fixed-12 sample/ms conversions, pitch-bend clamp/display hysteresis,
  stream buffer/DMA sizing, mic buffer 4096-frame cap, WaitSeq timer, event timeline
  cursor, event gain/throttle state, packed bitset, bracket token and beat-tick
  conversions). `Game.beat_position` uses `FUN_0023e3a8` and is exposed as
  `gh_stat` 51 / `window.__gh.beatPos`; the whammy axis conversion uses the
  translated negative-axis helper.
- Audio stems are decoded from the game's own VGS streams; missing lead notes/overstrums mute the
  lead stem using the original `unplayed_attenuation = -96 dB`. Master/song-select gains use the
  original `sound.dtb` values (-1.5 dB / -6 dB song-select). Star power activation drains
  proportionally using the original `deploy_rate = 0.125/s` (500 meter units = 4 s, full meter = 8 s).
- Options audio state (`FUN_0010d9f8`..`FUN_0010e998`, `FUN_0010e3a8`) is ported into
  `OptionsState`: band/guitar/fx volume ladder indices, `mute_fx` (-96 dB floor), lefty
  slots, stereo/pscan/widescreen flags and sync offset. Both web and native hosts apply the
  band and guitar ladder gains (`gh_band_gain`, `gh_guitar_gain`, `gh_fx_gain` exports);
  defaults are 0 dB so master gain remains 8413 (about 0.8413) and guitar gain 100.
- BeatMatchController mercury/whammy config (`FUN_002364a8`, `FUN_002366e8`,
  `FUN_00236658`), audio pan-scaled frames (`FUN_0011cf08`), star-power mix getters
  (`FUN_0011ef90`/`FUN_0011efc0`/`FUN_0011e1e0`), MasterAudio track selection
  (`FUN_002357c0`), audio presence latch (`FUN_00235ce8`/`FUN_00235d60`) and
  play_tracks config (`FUN_002381a0`/`FUN_00238210`/`FUN_00238a60`/`FUN_00238ac0`) are
  translated and unit-tested. No options-screen UI or analog whammy axis is exposed by the
  current hosts yet; the option controls are available through the exported
  `gh_set_volume_index`/`gh_set_mute_fx` functions.
- Menu/meta provider logic around `0x117xxx`-`0x11bxxx` is translated and unit-tested:
  song header grouping (`FUN_00117d10`/`FUN_00117d68`), provider symbol/list and track
  lookup (`FUN_00118300`/`FUN_00118338`/`FUN_00118408`/`FUN_001184d0`), song-provider
  message dispatch (`FUN_00118558`), venue provider (`FUN_00118a78`/`FUN_00118a90`/
  `FUN_00118b98`/`FUN_00118bc8`/`FUN_00118c70`/`FUN_00118e40`), character and store-skin
  providers (`FUN_0011a168`/`FUN_0011a2b0`/`FUN_0011a800`..`FUN_0011aa88`/
  `FUN_00119f88`..`FUN_00119fd0`), the practice section provider
  (`FUN_0011b5b8`..`FUN_0011bba8`), star thresholds (`FUN_0011c558`/`FUN_0011c670`),
  per-song statistics/streak state (`FUN_0011f140`..`FUN_0011f268`) and `modes.dtb`
  defaults/overrides (`FUN_00128618`).
- The menu reports the current venue stage index from the ported header/venue provider,
  results compute stars via the ported thresholds and show the 4-/5-star score thresholds,
  gameplay feeds the ported statistics/streak state (`gh_stat` 21-24), and the active mode
  selection uses the `modes.dtb` setup.
- Range `0x122000`-`0x14efff` menu/scoring/runtime helper translations are covered by
  unit tests: versus spread grading (`FUN_00144ff8`), profile-name validation
  (`FUN_00134ca8`), bitset/percent/fade/resources/panel and player broadcasts,
  profile slot bookkeeping, scoring point config and event accumulation
  (`FUN_0012a300`/`FUN_0012a500`), menu progress status records (`FUN_00140950`..)
  and frame timing stats (`FUN_0014e938`/`FUN_0014e970`/`FUN_0014eb50`). The
  scoring points config drives hit/base scoring, the crowd warning threshold
  (`FUN_00124df0`) drives the HUD low-rock warning and `gh_stat` 51, and the
  translated low-rock state is derived each frame. No progress/shop UI uses the
  status-record helpers yet; the engine callbacks are represented by fields and
  counters rather than live objects.
- Hammer-on/pull-off uses the original 170 ms threshold (`beatmatcher.dtb parser.hopo_threshold`) but simplified single-note grouping.
- The translated beatmatcher parser/controller state machines model engine callback/vtable
  objects as counters and fixed-capacity arrays (and the live `Game.beat_runtime` covers the
  first 16 chart notes only); the raw chart path still uses the reconstructed single-chart
  loader. Remaining functions in the assigned 0x23f000-0x252000 range are mostly
  audio/engine allocator, serialization/async-loader and DTA-node bodies that depend on
  engine vtables/global heaps.
- Sustain scoring follows the original 25-ticks-per-beat, 1-point-per-tick rule through the translated sustain state machine.
- Local 2-player Co-op/Face-Off/Pro Face-Off with per-part charts
  and per-player character/guitar/outfit/difficulty selects is implemented; see
  docs/multiplayer_charts.md.
- This is an unofficial fan reconstruction for interoperability and preservation. It ships no game
  data: everything is extracted from the user's own ISO.
