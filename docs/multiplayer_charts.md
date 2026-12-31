# Multiplayer charts (goal-multidata)

`tools/build_multi_data.py` extracts per-part note charts from the song
MIDIs (`expanded/songs/<id>/<id>.mid`, same parser/difficulty pitch
ranges/tail rules as `tools/build_data.py`: bases 60/72/84/96, lanes
base..base+4, star-phrase pitch base+7, 25 tail ticks per beat) into
`port/assets/multi_charts.bin` (+ `port/web/data/` copy) and emits
`port/src/multi_meta.blood`. The hosts pass `charts.bin || multi_charts.bin`
as one buffer; `gh.game.multi_blob_base` locates the `GHMU` blob right
after the GHCH section (computed from the GHCH index), so no host offset
bookkeeping is needed. Without the blob the game falls back to the
pre-existing identical-chart P2 behaviour.

## Slots (per song x difficulty, `multi_meta.PART_*`)

| slot | source |
|---|---|
| 0 LEAD | `PART GUITAR` |
| 1 COOP_LEAD | `PART GUITAR COOP`, else LEAD (flagged, blob aliased) |
| 2 RHYTHM | `PART RHYTHM`, else BASS, else LEAD (flagged) |
| 3 BASS | `PART BASS`, else RHYTHM, else LEAD (flagged) |
| 4 FACEOFF_P1 | LEAD notes/phrases with the P1 player marker (base+9) active at start |
| 5 FACEOFF_P2 | LEAD notes/phrases with the P2 player marker (base+10) active at start |

Fallback slots alias the source slot's blob (no duplicated bytes).

## Co-op assignment (P1 / P2 slots, `multi_meta.COOP_P1_PART` / `COOP_P2_PART`)

Derived from the `songs.dtb` track keys of the `song_coop` block when
present, else the main `song` block (modes.dtb `multi_coop` uses
`song_block=song_coop`, `midi_suffix=COOP`):

- block declares `rhythm`: P2 = RHYTHM; P1 = COOP_LEAD when a
  `song_coop` block and a `PART GUITAR COOP` track both exist, else LEAD.
  (17 songs rhythm; 15 of them have the COOP track — trogdor and gemini
  fall back to plain LEAD for P1.)
- block declares `bass`: P1 = LEAD, P2 = BASS (47 songs; "This bass is
  now available in Cooperative Mode", locale.dtb).

Co-op shares score/streak/crowd/star meter; star power deploys only when
**both** players tilt on the same frame (`multi_coop_tip1`,
`gh.game.coop_can_deploy`). The shared base score is the sum of both part
charts at each player's own difficulty. Star ratings are exact
(`FUN_0011ca28`/`FUN_0011c808` over `scoring.dtb`
`star_ratings.coop`): 4 stars at 2.0x the Medium `coop_max_scores` row,
5 stars at 2.0x the Expert row, regardless of the difficulties picked
(`gh.game.coop_star_rating` / `coop_star_threshold`; threshold score is
`int(2.0*max)+1`, literal 3 for 3 stars, 2000000/0 fallback with no row).
`gh_stat` 142 (`multi_coop_max`) latches the Expert coop maximum.

## Face-Off player markers (multi_vs, `separate_parts=TRUE`)

The split data is authored in `PART GUITAR`: sustained marker notes at
pitch `base+9` (player 1) and `base+10` (player 2) for every difficulty
(`base` = 60/72/84/96). The beatmatcher watcher defaults
`player_slot=9` (`FUN_00245030`) and `FUN_002468f8` sets record flag
bits 0/1 while those markers are active, gated on `separate_parts`
(modes.dtb `multi_vs` only) and >1 player; `midi_parsers.dtb` sends
player 0 to `PART GUITAR VS1` and player 1 to `PART GUITAR VS2` in
`multiplayer_vs`. No VS1/VS2 tracks or `song_vs` blocks ship in the
MIDIs/`songs.dtb`, so the engine generated the split from these markers.

Rule (per difficulty, at the note/phrase start tick): base+9 active ->
P1 chart (`FACEOFF_P1`), base+10 active -> P2 chart (`FACEOFF_P2`),
both active -> unison (both charts; 54,862 notes disc-wide), neither
active -> most recent marker carried forward (only 8 notes disc-wide,
at marker boundaries). FACEOFF_P1/P2 are pre-split per difficulty using
that difficulty's markers, so each player still picks their own
difficulty. Expert marker active-player segments (owner 0=P1 only,
1=P2 only, 2=both) are emitted as `multi_meta.FO_MARKER_*` for the HUD
waiting dim (`gh.game.fo_active_player` / `fo_player_waiting`).

This replaces the earlier EVENTS `[section]`-parity approximation,
which had no engine evidence: `[section]` markers feed the
practice-section provider (`FUN_0011d560` builds all section records;
`FUN_0011d850` flags their note spans), not the VS split.

## Pro Face-Off (multi_fo, `separate_parts=FALSE`)

Note-for-note: both players load LEAD at their own difficulty, separate
scores/meters, star power disabled (existing port rule).

## 2P selects

`SCREEN_MULTI_SELECT` (`gh.ui_practice`): per player character
(`ui.dtb CHARACTERS`, 11), outfit (LOAD_CHARACTERS stems, 1-2 each),
skin 0-3 (`photo_<outfit><skin>` + status render), guitar
(`guitars.dtb` catalog in `multi_meta.GUITARS`/`BASS_GUITARS`; co-op P2
may pick basses) and difficulty. TAB hands the cursor to P2 (fret edges
U/I/O/J + `/` confirm + K back, or gamepad-2 d-pad/buttons). Both ready
-> shared setlist -> run. P1 keeps `g.diff`, P2 uses `g.p2_diff`
(`gh_stat` 139); slots are `gh_stat` 143/144. Alternate P2 keyboard:
top-row Digit1-5 frets / Digit6 strum (hosts only; numpad aliases
unchanged). Either player pauses with ESC or gamepad BACK (both hosts
map BACK to the ESC edge; P2 ESC pauses in multiplayer).

## Pause / restart / results flow

Shared audio clock and stems for both players (one song position; host
whammy pitch uses the larger of the two deflections,
`gh_whammy_pitch`). Pause (either player) -> RESUME / RESTART (same
mode, both players reloaded from their slots+difficulties) / QUIT.
Results R = rematch (same restart path). Results CONTINUE/ESC in
multiplayer returns to the multiplayer mode-select shell
(`SCREEN_MULTIPLAYER`, just-played mode focused) instead of the
single-player setlist (`gh.game.multi_results_to_shell`); failed
multiplayer runs keep the multi results screen (both players' stats +
winner) rather than the SP lose screen. Competitive elimination
(`multi_failed`) still overrides the score comparison for the winner.
