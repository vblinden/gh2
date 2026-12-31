# GH2 PS2 highway visual parity plan

Goal: make the Blood port's highway/gems/HUD match the original PS2 look and
geometry. This plan is based **only** on the extracted disc tree
(`expanded/`), the full Ghidra decompilation (`decomp/full3/decompiled.c`,
`decomp/out3/function_strings.tsv`), the DTBs, and the already-translated
Blood helpers (`port/src/orig/translated_00.blood`). Machine-readable
dumps (`docs/highway_visual_data.json`) are generated locally, not shipped.

Confidence tags used throughout:

- **[DTB]** exact value in a DTB file.
- **[DEC]** value/formula recovered from decompiled C (`FUN_xxxx`) and/or
  already translated in `port/src/orig/*.blood`.
- **[INF]** inferred/calibration target for the software renderer — plausible,
  worked from the exact values, **must be verified against a capture/emulator
  screenshot** before treating as parity.
- **[UNK]** baked in `track.milo_ps2` / `hud/*.milo_ps2` meshes/materials.
  Those binary milos were not parsed in this pass (no milo parser in repo);
  names are known from `function_strings.tsv`, numeric mesh bounds/colours
  are not. Do not invent them as exact.

---

## 1. `track_graphics.dtb` — exact original values [DTB]

Parsed with `tools/dtb.py` from
`expanded/config/gen/track_graphics.dtb` (17 top-level entries, in file
order: `slot_colors, smasher, particles, STRING_SET, gems, gem, track_width,
horizon_y, remove_y, track_speed, alpha_dist, horizon_tail_clip,
nowbar_tail_clip, cam, init_gems, init_tails, multiplayer`). Full nested
dump is in the local `highway_visual_data.json: track_graphics_dtb_exact`.

| Key | Exact value |
|---|---|
| `slot_colors` (lane 0..4) | `green, red, yellow, blue, orange` |
| `track_width` | `20` (world units, total highway width) |
| `horizon_y` | `110` |
| `remove_y` | `-15` |
| `track_speed` Easy/Medium/Hard/Expert | `1 / 1 / 1.4 / 1.4` |
| `alpha_dist` | `40` |
| `horizon_tail_clip` | `7` |
| `nowbar_tail_clip` | `1.5` |
| `cam.near_plane / far_plane` | `50 / 200` |
| `cam.z_start / z_end` | `0 / 0.1` |
| `init_gems / init_tails` | `25 / 16` (pool sizes) |
| `gem.fps` | `30` |
| `gem.tail_glow_width` | `1.5` |
| `gem.tail_glow_tight_width` | `0.7` |
| `gem.sparkle_len` | `1.0` |
| `multiplayer.normal.track_offset` | `[8.85, 0, 0]` |
| `multiplayer.normal.track_scale` | `[0.85, 0.85, 0.85]` |
| `multiplayer.dual_perspective.track_scale` | `[0.76, 0.76, 0.76]` |
| `multiplayer.use_dual_perspective` | `TRUE` |
| `particles.combo2_angle` | `12` (degrees) |
| `particles.burn.normal / whammy / bonus` | `0 / 10 / 20` |

Materials / mesh names [DTB]:

- Smasher (receptor): `mats.normal=gem_smasher`,
  `mats.pressed=gem_smasher_%s`, `mats.ring=now_ring_%s`
  (`%s` = slot colour name above). Meshes [DEC]:
  `gem_smasher.mesh`, `smasher_rim.mesh`, views/anims
  `gem_smasher.view/.tnm`, `gem_smasher_hit.tnm` (`FUN_0015fce8`).
- Smash particles: `smash_normal.view`, `smash_star.view`,
  `smash_bonus.view`, combo1 `smash_combo.view`,
  combo2 `smash_combo_lightning.view` (rotated 12° in SP, `FUN_0015ca38`).
- Gem material formats: `gem_%s`, `tail_%s`, `tail_glow_%s`,
  `gem_starpower_%s`, `dot_top_hopo2_%s`.
- Gem parts (mesh types): `gem=kMeshGem`, `glow=kMeshGemGlow`,
  `top=kMeshTop`, `miss=kMeshGemMiss→kMeshGem`,
  `hopo=kMeshHopoTop→kMeshTop`, `star=kMeshStar→kMeshGem`,
  `top_star=kMeshStarTop→kMeshTop`. Instrument sets:
  `gem.sets.{guitar,bass,rhythm}=STRING_SET`.
- Extra gem/star meshes [DEC] (`FUN_00159dc0`):
  `blue_hopo.mesh, gem_bonus.mesh, gem_bonus2.mesh, star2.mesh,
  star_base.mesh, top_star_black.mesh, star_miss.mesh`, plus
  `star.tnm/.filt`, `gem_bonus.mnm`, `gem_bonus2.mnm`.

Loaders [DEC]: `FUN_0014fa70` (MiloTrack ctor: reads `alpha_dist`,
`horizon_y`, `track.cam`, `track_explode.cam`, side rails),
`FUN_00150db8` (cam near/far/z), `FUN_001595b8` (init gems/tails),
`FUN_00159dc0` (glow widths/sparkle), `FUN_0015f758` (burn 10/20/0),
`FUN_0015d760` (multiplayer vertex scale).

Already ported faithfully in `TrackGraphicsConfig`
(`port/src/orig/translated_00.blood:835-863`, `default_track_graphics()`,
`track_speed()`, `track_lookahead_ms()`, `track_scroll_per_tick()`,
`track_lane_offset/width`, `track_burn_config()`,
`track_lane_placement/render_x`). **Reuse those helpers; do not re-hardcode.**

Caveat on `track_lookahead_ms`: port computes `(1800/speed)` truncated
(1800 / 1285 ms). Derived from the original cursor math (Section 3) the
nowbar→horizon time is **1833 ms (speed 1.0) / 1310 ms (speed 1.4)** — ~2%
difference. Fix when replacing the projection (P1 below).

---

## 2. Surfaces × outfits × venues × songs — the critical correction

### 2.1 Surface selection is by outfit, not by venue [DEC][DTB]

Evidence chain:

1. `FUN_001536a8` builds the per-player surface list: it reads mode
   `track_surface_override`; if empty it falls back to the player-entry
   outfit string (`FUN_001264f8` entry = `*(global+0x2c) + idx*0xc4`,
   196-byte entries, string at entry `+0x3c`), then formats
   **`track/surfaces/%s_keep.bmp`** (`0x4071c8`). Loop is over players
   (`FUN_00126100` count: 1 SP, 2 MP — co-op/VS halves can differ).
2. Mode overrides (`expanded/config/gen/modes.dtb`): only
   `practice` and `tutorial` set `track_surface_override="rosewood"`;
   every other mode is `""`. Port: `ModeConfig.track_surface_rosewood`
   (`translated_00.blood mode_config`, `FUN_00128618`) — already correct.
3. Outfit source in quickplay: `FUN_00126828` reads
   `songs.<song>.<song_block>.quickplay.{venue,character_outfit,guitar}`
   and applies outfit/guitar to the player config. In career there is
   **no** outfit field in `campaign.dtb` (only
   `order/required_songs/cash/unlock_game_modes`): the outfit is the
   player's selected band outfit, persistent across tiers.
4. Venue source, by contrast, selects the **background world**:
   career = `campaign.dtb` tier (`order` = 8 rows of
   `[venue, 5 songs]`, below); quickplay/bonus = per-song
   `quickplay.venue` default. Venue worlds are
   `expanded/world/<venue>/gen/<venue>.milo_ps2` (+ `_chars/_bank/_mp/_coop`,
   `og/<venue>_geom/_lighting`). They have nothing to do with the
   fretboard texture.

Counterexamples that kill any venue→surface table (quickplay defaults in
`songs.dtb`): venue `theatre` alone uses `funk1` (Bad Reputation,
John the Fisherman, Killing in the Name, Last Child), `metal1` (Freya),
`classic` (…); outfit `funk1` alone appears at venues `fest, theatre,
big, small2`. Career tier venue ≠ quickplay venue for **32 of 40** career
songs (e.g. Beast and the Harlot: career tier `stone`, quickplay default
venue `theatre`, outfit `goth2`). Bonus songs are the exception that
proves the rule: for all 24 bonus songs the port's
`songs_meta.VENUE_OF[40..63]` **exactly equals** `quickplay.venue`
(verified; full per-song table in the JSON).

**Rule for the port:**
```
surface_outfit = "rosewood"               if mode in {practice, tutorial}
               = player_selected_outfit   otherwise (career)
               = songs[..].quickplay.character_outfit  (quickplay default)
bmp            = track/surfaces/<surface_outfit>_keep.bmp
venue          = campaign tier venue (career) / quickplay.venue (bonus/QP)
```
Never derive surface from venue, or venue art from outfit.

### 2.2 The 20 BMPs: 12 unique artworks [DTB files, measured]

All under `expanded/track/surfaces/*_keep.bmp`: **128×256, 8 bpp paletted**
(255 palette colours, 248 for goth; 33,844 bytes, 33,816 for goth),
top-down display = artwork upright (see §4 for BMP row order).

`_2` variants are **byte-identical** to `_1` (same MD5/SHA-256) for
alterna, deathmetal, glam, goth, metal, punk, rock, rockabill — the
`1/2` distinction is the character outfit variant, not fretboard art.
Unique artworks (12): `alterna1, classic, deathmetal1, funk1, glam1,
goth1, grim, metal1, punk1, rock1, rockabill1, rosewood`.
Full per-file data (hashes, mean/edge RGB, top-5 palette colours,
quickplay songs using each outfit) is in the JSON `surfaces.files[]`.

| Surface (outfit) | Artwork (display orientation) | Quickplay-default songs (examples) |
|---|---|---|
| `alterna1/2` | skull & crossbones over cobweb, pink hearts, green swirls | 25 songs (largest default; incl. tutorial songs) |
| `classic` | red dragon + pearl, blue-grey clouds | Can't You Hear Me Knockin', Carry On Wayward Son, Free Bird, Jessica, Surrender, Sweet Child, Gemini |
| `deathmetal1/2` | battle axe/hammer over shield, purple sky | Laid to Rest, Red Lottery |
| `funk1` | all-seeing eye over pyramid, ringed planet | Bad Reputation, Girlfriend, John the Fisherman, Killing in the Name, Last Child, YYZ, Elephant Bones |
| `glam1/2` | pentagram wreath + large red rose | Cherry Pie, Shout at the Devil, Tonight I'm Gonna…, Trippin'…, Jordan, Trogdor |
| `goth1/2` | white owl in flight, crescent moon/stars | Beast and the Harlot (`goth2`), Fall of Pangea, Less Talk…, X-Stream |
| `grim` | pile of skulls/spine (tan horror) | *none* — store outfit (9000, `store.dtb`), selectable only |
| `metal1/2` | black scorpion over gold cross | Freya, Hangar 18, Mother, Strutter, War Pigs, Arterial Black, Six, Light That Blinds, Thunderhorse |
| `punk1/2` | cartoon bombs/missiles + mushroom cloud | Carry Me Home, Institutionalized, Madhouse, Search and Destroy, Who Was in My Room…, FTK, Laughtrack |
| `rock1/2` | eagle clutching skull, snakes | Heart-Shaped Box (`rock2`), Monkey Wrench, Stop, Them Bones, Woman, Collide, Lady Lightning, Parasite, Raw Dog |
| `rockabill1/2` | swallow, dice, red stars (tan tattoo) | Misirlou, Psychobilly Freakout, Rock This Town, Mr Fix It, Soy Bomb |
| `rosewood` | plain reddish-brown wood grain | *none* — practice/tutorial override only |

Other `_2` quickplay defaults: only `rock2` (9) and `goth2` (4) appear;
the remaining `_2` outfits are player-selectable variants sharing the
`_1` art. Outfit families [DTB `gh2.dtb characters`]:
punk/alterna/glam/goth/metal/rockabill/rock/deathmetal ×2, plus single
`classic`, `funk1`, `grim` (19 outfits; +`rosewood` mode override = 20
BMPs). `grim/classic/funk1` are also store items in `store.dtb`
(grim 9000; classic/funk1 4000).

### 2.3 Venues / tiers [DTB `campaign.dtb`, `gh2.dtb`]

`gh2.dtb venues = battle, small1, small2, big, theatre, fest, arena,
stone`. `campaign.dtb order` (tier = venue, 5 songs each, in order):

| Tier | Venue id | Port display name (`venue_name_by_index`) | Career songs |
|---|---|---|---|
| 0 | `battle` | Battle of the Bands | Shout, Mother, Surrender, Woman, Tonight… |
| 1 | `small1` | The Rat Cellar | Strutter, Heart-Shaped Box, Message…, You Really Got Me, Carry On… |
| 2 | `small2` | The Blackout Bar | Monkey Wrench, Them Bones, Search and Destroy, Tattooed…, War Pigs |
| 3 | `big` | RedOctane Club | Cherry Pie, Who Was in My Room…, Girlfriend, Can't You Hear Me…, Sweet Child |
| 4 | `theatre` | Rock City Theater | Killing…, John the Fisherman, Freya, Bad Reputation, Last Child |
| 5 | `fest` | Vans Warped Tour | Crazy on You, Trippin'…, Rock This Town, Jessica, Stop |
| 6 | `arena` | The Arena | Madhouse, Carry Me Home, Laid to Rest, Psychobilly…, YYZ |
| 7 | `stone` | Stonehenge | Beast…, Institutionalized, Misirlou, Hangar 18, Free Bird |

(`default_band` in `gh2.dtb`: metal_singer/bass/drummer.) Per-venue world
file lists are in the local `highway_visual_data.json: venues_and_tiers.tiers[]`.

---

## 3. Original geometry: world, scroll, spawn, camera [DEC]

Coordinate system (MiloTrack): `X` across the board, `Z` along the board
(distance ahead of the nowbar), gems sit on the board plane.

- **Lane centres:** `(lane-2)*4` world units = **−8, −4, 0, +4, +8**;
  lane width `20/5 = 4` (`FUN_001524c8/FUN_001524f8`,
  `track_lane_offset/width`). Lefty: `lane → 4-lane` first.
- **Lane rotation:** the third lane-view group (combo2 gems) is rotated
  `(lane-2)*12°` = **−24°, −12°, 0°, +12°, +24°** in SP only
  (`FUN_0015e4f8` builds the cos/sin matrix, rotation negated for lefty;
  `FUN_0015ca38` creates groups at 0°, 0°, combo2_angle;
  `track_lane_placement`, `track_combo2_model_angle_rad`).
  `FUN_00154fb0` projects a world point by viewport-scaled NDC.
- **Scroll cursor:** `cursor = time_ms * track_speed * 0.06`
  (`FUN_00152490` scale = `track_speed*0.06`; `FUN_001564f8` update).
  ⇒ **60 units/s at speed 1.0, 84 units/s at speed 1.4.**
- **Spawn/retire:** an event spawns when `event_start < cursor + 110`
  (horizon) and is removed when `event_end < cursor − 15` (remove)
  (`FUN_001564f8`, `track_event_should_spawn/remove`). Visible span =
  `110 − (−15) = 125` units; nowbar is at the cursor (offset by
  `nowbar_tail_clip=+1.5` for gem/tail updates, `FUN_00156938`).
  Derived times: horizon lookahead **1833 ms / 1310 ms**,
  full visible transit **2083 / 1488 ms**, overshoot past nowbar
  **250 / 179 ms** (speed 1.0 / 1.4). See JSON `derived_geometry`.
- **Tick scroll:** `(110−(−15))*1.01 / tick_rate` = **4.2083 units/tick
  @30 Hz SP, 6.3125 @20 Hz MP** (`FUN_0015bc88`; tick rate 30 Hz SP /
  20 Hz MP, `track_tick_rate`). Anim frame = `(t−start)*0.03` (30 fps).
- **`alpha_dist=40`:** fade-in distance at the far end (units):
  alpha ramps over the last 40 units before the horizon
  ≈ 667 ms @1.0 / 476 ms @1.4. Loader `FUN_0014fa70` stores it on the
  track (`track_fade.trans` mesh exists, `FUN_00154bd0`). Exact curve is
  in the milo material [UNK]; linear ramp over 40 units is the
  recommended reconstruction [INF].
- **Tail clips:** `horizon_tail_clip=7` units, `nowbar_tail_clip=1.5`
  units (`FUN_00155d58` stores horizon/remove/nowbar-clip on MiloTrack;
  `FUN_00156938` adds the 1.5 offset). Treat tails as clipped to
  `Z ∈ [−1.5, 110−7]` in world units [INF mapping of the named clips].
- **Camera config in DTB:** near 50, far 200, `z_start=0, z_end=0.1`
  (`track.cam` / `track_explode.cam`, `FUN_00150db8/FUN_00152398`).
  Camera **position/FOV are in the milo** (`track.cam` view) [UNK].
  Helpers: `track_camera_sync_bounds` (`FUN_00160b20`, all cams reach far
  plane together), `track_camera_aspect_fov` (`FUN_00160d18`,
  `version<6 ⇒ hFOV factor /0.75`).
- **Multiplayer:** track offset `x=+8.85`, scale `0.85`
  (dual-perspective `0.76`, `use_dual_perspective=TRUE`);
  `FUN_0015d760` scales track vertices by the scale when players > 1.
  The port draws the dual-perspective view: each half shows the whole
  camera picture over a half-width rect, scale `0.76` about the nowbar
  (`pane_view_proj` in `game.blood`).

### 3.1 Pinhole replacement for the port's fake perspective [INF]

Port today (`game.blood highway_half_width/perspective_y`,
`draw.blood perspective_fraction`): half-width `118+212*smoothstep(y)`
(124→540) and `y(Z)` via `s/(0.45+0.55s)`, `s=Δms/lookahead`. These are
independent inventions — width and note-Y don't come from one camera, so
gem sizes/heights can't be consistent. Replace both with **one pinhole
camera** in world units:

```
rate(speed)  = 0.06 * speed                  // units per ms
Z(note)      = (note_ms - song_ms) * rate    // 0 at nowbar, +110 at horizon
rate1: horizon lookahead = 110/rate          // 1833ms / 1310ms - fixes §1 caveat
```

Camera at `(0, H, −D)`, pitched down toward `+Z`, focal `f` px (960×540):

```
denom(Z)     ≈ D + Z                          // small pitch approx; use full
half_w_px(Z) = f * 10 / denom(Z)              // board half-width (X=±10)
lane_w_px(Z) = f * 4  / denom(Z)              // one lane (X width 4)
screen_x(X,Z)= 480 + f * X / denom(Z)         // lefty: X -> -X for gems only
screen_y(Z)  = from pitch/H rotation          // calibrate (below)
gem_w_px(Z)  = f * GEM_W / denom(Z)           // GEM_W≈3.6-3.8 units [INF]
alpha_fade(Z)= clamp((110 - Z)/40, 0, 1)      // alpha_dist fade-in
```

Calibration targets (match these first, they are the visible contract):
horizon line `y=124` at `Z=110` (original 110 units scaled to 540p;
port `TRACK_HORIZON_SCREEN_Y=124`), hit line `y=448` at `Z=0`
(port `HIT_Y`), board bottom `y=540` at `Z≈−15…−25`.

Worked start point from the port's current widths [INF]: current
half-widths are 118 px @ horizon and ≈303 px @ hit line. Solving
`f/(D+110)=11.8`, `f/D=30.3` gives **`D≈70` units, `f≈2120` px**.
Then choose `H`/pitch so `screen_y(110)=124`, `screen_y(0)=448`
(two constraints, two unknowns — solve numerically in code init or
hard-code the solved pair after a one-off solve). Verify: a gem at
`Z=55` (half-way) should sit noticeably above screen mid-height
(perspective compression), and `lane_w_px` should ≈ `half_w/2.5`.

Keep the Blood helpers as the source of truth: add
`track_world_z(delta_ms, diff)`, `project_x(x,z)`, `project_y(z)`
next to `track_lane_render_x` in `translated_00.blood`, and make
`lane_edges/highway_half_width/perspective_y` thin wrappers over them.
Delete `perspective_fraction`'s magic `0.45/0.55` once calibrated
(its test in `draw.blood` will need updating — call that out in the PR).

---

## 4. Fretboard surface texture: UV, tiling, rotation [DEC files + INF UV]

Original objects [DEC]: `track_surface5.mesh` (the board),
`track_lane_lines5.mesh` (longitudinal separators), `track_mask.mesh`,
`track_fade.trans`; surface material `track_surface.mat/.tex/.mnm/.filt`
with `surface_flash_2..4.mnm` for hit flashes (`FUN_00155040`,
`FUN_00154bd0`). The texture name is swapped per outfit (§2.1);
geometry/UVs are fixed in the milo [UNK exact UVs].

Mapping (corrected against `track.milo_ps2`):

- **The art scrolls with the notes.** `track_surface.mnm` moves the
  material's V offset 0→−1 over frames 0–100, looped by
  `track_surface.filt`, and the board mesh spans one tile per 99.3
  units. So the offset is `scroll cursor / 100` tiles
  (`board_scroll` in `game.blood`). An earlier version of this plan
  called the surface static; the animation lives in the milo, not in
  the note update path.
- **U:** image left→right = `X −10→+10` (lane 0/green at image left).
  No mirroring, including in lefty mode (lefty flips lane *offsets*,
  there is no surface-flip code path found).
- **V:** artwork **top** (display row 0) at the horizon (`Z=+110`),
  artwork **bottom** at/below the remove end (`Z=−15`). So at the hit
  line (`Z=0`) you are at `110/125 = 88%` down the artwork; the bottom
  12% is below the hit line, visible toward the screen bottom.
  BMP files have positive height ⇒ file rows are bottom-up: when
  converting the palette, **flip rows** (display row 0 = last file row)
  or sample with `v` inverted. Getting this wrong puts the dragon's
  head at the horizon upside-down.
- **Sampling (software):** per scanline, invert `screen_y → Z`, compute
  board `x0(Z)..x1(Z)` from the pinhole (§3.1), then per pixel
  `u=(X+10)/20`, `v=(110−Z)/125`, sample bilinear (PS2 GS linear
  filtering is the closest default), clamp edges. Dark left/right
  edge columns are baked into every BMP (measured mean RGB left/right
  ≈½ centre for rosewood: left `[46,23,19]` vs centre `[104,52,43]`) —
  they will appear for free; do not add another vignette on the board.
- **Asset packing:** dedupe to the **12 unique artworks**; convert
  8 bpp palette → RGB888 at build time (as `build_ui_assets.py` does
  for status/poster art), append to `ui.bin` as a surface atlas
  (12×128×256×3 ≈ 1.2 MB). Keyed by outfit name; `rosewood` selected
  by mode override, everything else by outfit (§2.1 rule). Load
  failures should fall back to rosewood, mirroring the empty-override
  fallback direction.

---

## 5. Lane separators, rails, mask/fade [DEC names + INF sizes]

- **Lane lines:** `track_lane_lines5.mesh` — longitudinal lines at lane
  boundaries `X = −10,−6,−2,2,6,10`. Render as world-width quads
  (~0.12–0.2 units wide [INF]) projected with the same camera, colour
  pale warm grey. Port today: `fill_trap_a` strips 2 px @top / 4 px
  @bottom, alpha 165 outer / 100 inner, `rgb(205,195,185)` — keep the
  *look* as the starting calibration, but drive width from world units
  so it thins correctly at the horizon.
- **Side rails:** `track_side_rails5.mesh/.mat` (`FUN_0014fa70`).
  Place at `X = ±(10.4 … 11.4)` units [INF], same projection.
  Port today: 9 px @top / 17 px @bottom outside the board,
  `rgb(150,86,88)` a130, gold a200 in star power — use as starting
  colours; original rail material colour is in the milo [UNK].
- **Mask/fade:** `track_mask.mesh` + `track_fade.trans` + `alpha_dist`
  (§3): apply the 40-unit far fade to board edge/rails/beats equally
  so the horizon dissolves instead of ending in a hard trapezoid edge.
  The board texture itself fades via `alpha_fade(Z)` multiplied into
  the sample (darken toward horizon, don't alpha-to-background).

---

## 6. Gems, receptors (smashers), tails [DTB mats + DEC + INF sizes]

Structure [DTB]: every gem is up to four mesh parts —
`gem` (body), `glow`, `top`, + variant (`miss/hopo/star/top_star`
falling back to body/top). Colours come from `gem_%s` / `tail_%s` /
`tail_glow_%s` / `gem_starpower_%s` materials with `%s` = slot colour
name. **Actual RGB values are in milo materials [UNK]** — DTB gives
names only. The port's invented lane colours
(`game.blood lane_color`: green `46,204,80`, red `232,48,48`,
yellow `245,196,32`, blue `52,132,235`, orange `243,128,32`, plus dark
variants) are saturated and in the right hue family (GH2 gems are
bright flat colours with a white/light top face and dark outline);
keep them as the working palette, label as [INF], and re-sample from a
capture if parity of exact RGB is required. Do not change hues:
green/red/yellow/blue/orange is [DTB].

### 6.1 Gems

Mesh world size is in the milo [UNK]. Working model [INF]: a flat-ish
disc of diameter **≈3.6–3.8 units** (≈90–95% of the 4-unit lane —
matches port `gem_edge` 92–100% band widths), lying on the board
(`Z`-extent = diameter), so its screen height comes from projection,
not a formula. Replace port `gem_height(lw)=clamp(30%·lw,6,32)` with
projected world height; drop the clamp (it distorts near-horizon gems).

Shading (keep port band structure — it already mirrors the parts):
outline shell (+2 px [INF]) → body (52% width at top edge, 96% @25%,
100% @65%, 58% @bottom — these are the port's chamfer profile,
`draw_gem_bands`) → top cap (top 20%, full white for HOPO
`kMeshHopoTop`, else body→white 60%) → bottom shade (black a45 over
bottom 35%) → star inlay (gold-dark `rgb(185,115,0)`, radius 28% of
height, only when `Z` large enough to read, port gates `h≥14`).
Star gems: body mixed toward cream `rgb(255,232,170)` 115/255 +
gold glow shell a120 (`gem_starpower_%s`); SP-active non-star gems get
the weaker glow a75. HOPO gems also draw the small white `dot`
(`dot_top_hopo2_%s`) — port's white top cap is the current stand-in.

Rotation: ordinary/star gems use angle-0 lane groups; combo2 gems use
±24° outer rotation (§3). Port currently does not rotate gem sprites
by lane — with flat discs this is only visible on the top-face
highlight; lowest priority, note for later.

### 6.2 Receptors / smashers (nowbar rings)

Smasher per lane [DEC `FUN_0015fce8`]: meshes `gem_smasher` + rim,
mats `gem_smasher` (normal), `gem_smasher_%s` (pressed, per slot
colour), `now_ring_%s` (the strike ring). Position `X=lane offset`,
`Z=0` (nowbar, §8). World size [UNK]; port model (keep as starting
point): ellipse `rx=clamp(30%·lane_w,18,36)`, `ry=58%·rx`,
ring thickness `max(rx/5,3)`, unheld fill = lane-dark colour, held/
flash fill = lane colour lightened 50%→white + white specular blob.
Under the pinhole, derive `rx(Z=0)` from a world diameter
(≈2.2 units [INF] ⇒ `rx_px = f·1.1/D`) and delete the px clamps.
Press feedback: ring flashes and expands (port: grow `(140−remain)/10`
over 140 ms, alpha `remain·170/140`; miss: red ring grow over 200 ms) —
timings are port inventions [INF]; originals are `.tnm` anims
(`gem_smasher_hit.tnm`) [UNK durations]. Keep, flag for capture timing.

### 6.3 Sustain tails

Parts: `tail_%s` core + `tail_glow_%s` glow (+ `dot` sparkle).
Exact constants [DTB]: `tail_glow_width=1.5`, `tail_glow_tight_width=0.7`,
`sparkle_len=1.0`. Implement literally:
`glow_half_width = core_half_width × 1.5` normally,
`× 0.7` when tight (tail squeezed by a following note/chord —
port already detects the next-note cap, `ghost_note_pass`).
Core width world ≈1.0 unit (25% of lane) [INF] (port: core 24%,
glow 46%, highlight 10% of lane width — ratios preserved if you set
core=0.98u, glow=1.47u). Sparkle segment length 1.0 unit at the tail
head [INF axis].

Tail Z-span [DEC, with caveat]: `track_note_tail_bounds`
(`FUN_0024a5d0`): `(t−now)·200+5`, cap at next note `−1`, min thickness
1, `+5` top pad, strike offset 12, nowbar offset 2. **The 200/s scale
is that helper's own draw space and conflicts with the MiloTrack
60·speed units/s** — do not mix them. For the highway, use §3 rates:
`Z_head = (start−now)·rate`, `Z_tip = (end−now)·rate`, cap tip at
`next_Z − 1 unit`, min length 1 unit, clip to `Z ∈ [−1.5, 103]`
(nowbar/horizon clips §3). Active (held) tails burn from the hit line
to `Z_tip`; released tails dim to the dark core (port `state==3`
stub is correct behaviour, keep). Pending tails are drawn *before*
heads (port two-pass `ghost_note_pass(tails=true)` then heads —
keep: original pool is `init_tails=16` separate from `init_gems=25`).

Fade: multiply tail/gem alpha by `alpha_fade(Z)` (§3, 40-unit ramp).

---

## 7. Beat lines — must move to the song tempo map [DEC] (P1)

Original [DEC]: beat events are built per-song on an eighth-note grid
from the tempo/time-signature map (`FUN_0015d550` loop,
`FUN_0015d650` clock: **480 ticks/beat, 240-tick eighth step, 120-tick
sixteenth sub**; `FUN_0015d620` phase: tick 240→1 eighth, beat 0→3 bar,
else 2 beat; `FUN_0015d738` beats-per-bar from the sig map, default 4).
Events are scheduled in track space (`FUN_00152930`: position =
time × `track_speed×0.06` — same rate as §3), activated at
`cursor+horizon` (110) / `cursor+remove_y` (−15) in the MiloTrack spawn
path (`FUN_001529f0/FUN_00152b58`; the generic scheduler's cull/activate
offsets are the fields stored from `horizon_y/remove_y` in
`FUN_00152658` — the port's separate beat-event queue currently uses a
`−2.0` cull offset in `reset_track_beat_events`, do not copy that),
pooled by kind (`FUN_0015c438/FUN_0015c720/FUN_0015c790`):
**kind 0=`quarter_beat_line5.mesh`, 1=`half_beat_line5.mesh`,
2=`beat_line5.mesh`, 3=`bar_line5.mesh`**. The shipped eighth-step
clock only emits kinds 1/2/3; kind 0 (sixteenth) is defined but unused
by `FUN_0015d620` as shipped. Line mesh sizes/colours are milo [UNK].

Port today is wrong for real songs: fixed 250 ms grid (120 BPM loop),
kinds by `%2000/%500` (game.blood `BEAT_LINE_STEP_MS`,
`beat_line_kind`), thickness `5/3/2 + near/2`, alphas `175/115/55`,
colours cream/pale/grey (all [INF] inventions).

Fix: generate beat events from the chart's tempo map
(`(beat_time_ms, kind)` at every eighth), convert with the §3 rate to
world `Z`, draw each as a transverse quad across `X∈[−10,10]`:
world thickness bar > beat > half > quarter
([INF] start: 0.8 / 0.5 / 0.3 / 0.18 units), alpha hierarchy
bar 175 > beat 115 > half(eighth) 55 (port values as start, colours
pale cream→grey, brightest at bar). Fade with `alpha_fade(Z)`.
Spacing then varies with BPM/meter exactly as the original; at
120 BPM 4/4 it degenerates to the port's current 250/500/2000 pattern,
which is a good regression test.

---

## 8. Nowbar / strike line [DEC]

- Blend state steps `±0.1` per update toward active/inactive, clamped
  `[0,1]` (`FUN_001564f8`, port `track_nowbar_step` +
  `Game.nowbar` — already correct, keep).
- Strike position = nowbar base − 2; note strike offset 12 in the
  tail helper's space (`FUN_0024a5d0`) — see §6.3 caveat; in MiloTrack
  space the receptor/`now_ring_%s` sits at `Z=0` and gem updates are
  offset `+1.5` (`nowbar_tail_clip`).
- Port rendering (keep as [INF] start): cream line 3 px (6 px on
  strum flash), halo `±(6·nowbar+3)` px alpha `75·nowbar`, lane tick
  marks at boundaries. Under pinhole, draw the strike line as a world
  quad at `Z∈[−0.8,+0.8]` across the board, halo as a soft quad
  `Z∈[−3,3]` alpha ∝ nowbar. Colour `rgb(255,245,220)`, gold in SP.

Star-power phrase start marker: port draws a gold bar + star at the
incoming phrase start (alpha 200) — original marks phrases via the
star gems themselves (`gem_starpower_%s` + `star2/star_base` meshes);
keep the marker as a readability aid [INF], it has no DTB equivalent.

---

## 9. Star-power overlay [DTB burn + DEC]

Constants [DTB]: ready at `0.5`, phrase award `0.25`, deploy rate
`0.125/s` SP (`0.0833` coop) (`scoring.dtb`, already `StarPower` in
port), burn intensities `normal 0 / whammy 10 / bonus 20`
(`FUN_0015f758`). Materials [DEC `FUN_00150908`]:
`track_fade.mat/track_add.mat`, `smash_flamelight.mat`,
`star_base.mat` — i.e. an additive gold wash over the track.

Recommended mapping (port alphas as starting values, now tied to burn):
- SP active (capturing phrase): whole-board gold wash
  alpha ≈ `burn.bonus` (20) [INF from port 14+6 pulse].
- Whammying a sustain: tail glow `+burn.whammy` (10) and rail/receptor
  ring brightens (`now_ring_%s`).
- Gems/tails in SP: gold glow shells (§6), rails gold a200.
- Smash particles switch to `smash_star.view` / `smash_bonus.view`
  variants for star/bonus hits (port has no particles yet — P2).
Pulse timing in port (180 ms) is [INF]; originals are `.tnm` anims.

---

## 10. HUD [DEC structure; positions/colours milo-baked]

Original HUD is **not** flat rects: it is 3D-ish milo panels
(`expanded/hud/gen/`: `hud.milo_ps2` SP, `hud_1p_nocam/hud_2p_nocam/
hud_coop/hud_vs/hud_sp/hud_practice/hud_blank`, plus component milos
`crowd_meter, star_meter, score_meter, score_display, streak_display,
lead_meter, coop_*`). Component contracts [DTB `hud_objects.dtb` +
DEC handlers in `translated_*` (`FUN_0028fdd8, FUN_00291af0,
FUN_00292320, FUN_00293320, FUN_00294388/5370`)]. Exact positions,
sizes and colours are in those milos [UNK] — the port's current rects
(`draw_rock_meter`: panel `[12,10,284,96]`, bar `[26,40,228,16]`,
SP bar `[26,84,228,15]`; `draw_score_hud`: panel `[690,10,258,202]`,
progress `[706,170,228,5]`) were guesses and are gone.
`hud_sp.milo_ps2` is a 3D scene seen through `metacam.milo`'s camera
(768 units back, 34.5° vertical): score/streak hang under
`hud1_score_meter0.view` at the bottom left, rock/star power under
`hud1_rock_meter.view` at the bottom right, each turned about 40°
towards the middle (`hud_score_group` / `hud_rock_group` in
`scene_render.blood`, including the slide-in and shake keys). On the
16:9 screen each side keeps its 4:3 picture and moves to its edge.

Structural parity targets (implement these behaviours):

- **Crowd/rock meter** (`BandCrowdMeterDir`): `value∈[0,1]` drives
  `needle_anim`; zone anims `red/yellow/green` + `warning_anim`
  (test values red=0, yellow=0.5, green=1). Thresholds [DTB scoring]:
  `warning_level=0.15`, `lose_level=0.01`. Port's segmented
  red/yellow/green bar + needle + warning tick at 15% + `LOW ROCK!`
  blink is functionally equivalent; if recalibrating, prefer the
  original needle-gauge read (zone recolours the whole meter) over
  three static segments. Crowd ranges/weights per difficulty are
  already in `CrowdMeter` (don't touch).
- **Star meter** (`BandStarMeterDir`): three groups —
  `main_group` always, `ready_group` drawn/pulsing only at
  `value ≥ 0.5` (`ready_level`), `fill_group` while filling/using;
  `engage_anim_1/2` while the player is trying to deploy; coop uses
  `kPlayerShared`. Port (gold fill, 50% ready tick, PRESS X pulse,
  ACTIVE) already matches this contract.
- **Score** (`BandScoreDisplay`): one mesh per digit,
  `digit_mats[0..9]` + `blank_mat`; update `FUN_00291af0` fills
  right-to-left, blank leading digits. Digit count is milo [UNK];
  coop max score in DTB is 282,272 (6 digits) and solo maxes stay
  <1M ⇒ **6 digit meshes (7th blank spare)** [INF]. Port's
  right-aligned shadowed numerals are equivalent; switch to fixed-
  width digit cells with blank leading when recalibrating.
- **Streak/multiplier** (`BandStreakDisplay`): LED meshes+mats per
  streak colour, multiplier digit + `X` mesh, `mult_glow_mesh`,
  `shake_anim` on new streak tier, `blown_mesh_1/2` shown for
  `blown_display_time` (range 0–5 s in DTB, shipped value in milo
  [UNK]; port feedback popups 260–420 ms are a different element —
  keep both, add a blown-streak flash of ~1–2 s [INF] if capture
  confirms). Multiplier thresholds 10/20/30→×2/×3/×4 already ported.
- **Lead meter** (VS only, `BandLeadMeter`): needle + ahead-glow
  meshes + lens mats (neutral/P1/P2), pegged anims at huge diffs.
  Skip until VS exists; note `score_diff` sign convention.
- **Slide-in** (`hud_panel.dtb` [DTB]): `METER_END_FRAME=480`,
  `WIN_MESSAGE_SECS=3`; on song start meters slide in over **0.5 s**
  (`meters_slide_in.view`, `period=0.5 kTaskSeconds`) with the
  `meter_slide` SFX delayed **0.25 s** (skipped in attract);
  intro-skip jumps straight to frame 480 + meters shown; win message
  shows 3 s; `hud_file` per mode from `modes.dtb` (§2 modes table in
  JSON: SP=`hud_sp`, practice=`hud_practice`, VS=`hud_vs`,
  coop=`hud_coop`, default/attract=`hud_blank`, hidden in
  tutorial/attract via `show_hud`). Port currently pops HUD in
  instantly — add the 0.5 s slide (panel x-offset ease) [INF ease].

---

## 11. Venue backgrounds [DTB ids + INF art direction]

Original: full 3D worlds per venue (`world/<v>/gen/<v>.milo_ps2` +
chars/bank, `og/<v>_geom/_lighting`) with band characters on stage,
crowd, lighting rigs, and camera cuts (`FUN_0011f3f0` camera-cut reset
family). The software renderer cannot reproduce those milos; target
**composition parity**: same horizon position, band silhouettes centred
above the vanishing point, crowd band below the stage line, per-venue
palette/silhouette, spotlights/beams.

Port today (`draw_background`, venue-independent): purple gradient,
3 swaying spotlight traps, stage-floor gradient `y≥380`, amp stacks at
`x=0/870`, horizon glow at `(480,132)`, 24 bouncing crowd silhouettes
at `y≈352` (excited bounce ≥15 combo or SP). Extend it with a
`venue_id` parameter (from §2.3, career tier or quickplay venue):

| Venue | Silhouette/palette direction [INF from name/world files] |
|---|---|
| battle | cramped bar stage, banner backdrop, warm tungsten |
| small1 | basement cellar, brick/low ceiling, bottle-throw crowd (world has `bottle_throw` type) |
| small2 | blackout bar: very dark, sparse neon/point lights |
| big | larger club stage, proscenium/truss, brighter house lights |
| theatre | ornate theatre: curtains, balcony boxes (world has `shadow_town` geom) |
| fest | outdoor festival: sky gradient, truss towers, dusk |
| arena | big arena bowl, screens/light rigs, deep crowd |
| stone | Stonehenge: stone silhouettes, dusk sky, no roof |

Keep the horizon glow anchored at the vanishing point (`y≈124–132`,
x=480) — it must sit where the board disappears in *your* projection.
Crowd excitement rule (combo≥15 or SP) is a port invention; reasonable
[INF], keep. Band figures: add 3–4 simple silhouettes (singer centre,
guitarist, bassist, drummer rear) above the horizon line, swaying to
`beat_phase` — currently absent in gameplay (only in menus via
status art). Character models/outfits per venue are milo [UNK].

---

## 12. Prioritised implementation steps

**P0 — correctness of mapping (do first, small diffs)**
1. Surface selection rule §2.1 in the asset/game layer: outfit→BMP,
   `rosewood` for practice/tutorial, dedupe 12 artworks, palette→RGB
   at build, flip BMP rows. Acceptance: practice song shows rosewood;
   QP song with `funk1` default (e.g. Bad Reputation) shows funk art;
   changing career outfit swaps art without venue change.
2. Fix lookahead to horizon-derived 1833/1310 ms (or superseded by P1
   pinhole `Z` — do P1 instead of patching the constant alone).

**P1 — projection + beat grid (the visible parity core)**
3. Pinhole camera §3.1: `project_x/y`, `Z(note)`, `alpha_fade(Z)`;
   rewire `lane_edges`, gem/tail widths & heights, rails, lane lines,
   beat lines, nowbar quad to world units; delete smoothstep +
   `perspective_fraction` magic. Calibrate `D,f,H,pitch` to
   `y(110)=124, y(0)=448`. Tests: lane edges at Z=0/110, gem width
   ratio hit:horizon ≈ `(D+110)/D`.
4. Beat lines from tempo map (§7): eighth grid, kinds 1/2/3
   (half/beat/bar), world thickness+alpha hierarchy, `alpha_fade`.
   Regression: 120 BPM 4/4 ⇒ 250/500/2000 ms pattern unchanged.
5. Surface texture quad (§4): one static tile, `v=(110−Z)/125`,
   bilinear sample, edge-clamp baked darkening. Screenshot-check
   dragon orientation (head down-board, not flipped).
6. Tail widths via `×1.5 / ×0.7` glow multipliers + world clips
   `[−1.5, 103]` (§6.3); gem disc via projected world diameter (§6.1).

**P2 — feedback/HUD structure**
7. HUD slide-in 0.5 s + end-frame skip (§10); digit-cell score with
   blank leading (6 digits); blown-streak indicator.
8. SP burn mapping (§9): wash alpha tied to `burn.bonus=20`,
   whammy `+10` on tails/rings; smash particles (`smash_star/bonus`)
   when the particle system lands.
9. Venue-parameterised background (§11) + band silhouettes.

**P3 — verify unknowns against captures/emulator**
10. Surface tiling test (§4): single-tile vs repeat-every-40 — compare
    a mid-song screenshot; also lefty surface mirroring.
11. Milo-baked numerics if a `milo_ps2` parser becomes available:
    `track.cam` pose/FOV (replace §3.1 calibration with true values),
    `track_surface5` UVs, gem/smasher mesh bounds, beat-line mesh
    sizes/colours, HUD panel rects/colours, `blown_display_time`,
    smasher `.tnm` timing. Update the JSON `[UNK]` entries then.
12. Exact lane RGBs from `gem_%s` materials [UNK] vs port palette.

---

## Appendix: key function map

| Area | Functions |
|---|---|
| Track ctor / cam | `FUN_0014fa70`, `FUN_00150db8`, `FUN_00150db8→FUN_00152398`, `FUN_00150c70` (explode) |
| Surface | `FUN_001536a8` (path), `FUN_00155040` (TrackSurface), `FUN_00154bd0` (surface/lane-lines/mask/fade), `FUN_001535d8/f0` (get/ready) |
| Scroll/spawn | `FUN_00152490`, `FUN_001524c8/f8`, `FUN_001564f8`, `FUN_0015bc88`, `FUN_00156938`, `FUN_00156788`, `FUN_00157868`, `FUN_00157de0` |
| Gems/smasher | `FUN_00159dc0`, `FUN_0015fce8`, `FUN_0015ca38`, `FUN_0015e4f8`, `FUN_0015d760` |
| Beat lines | `FUN_0015c438`, `FUN_0015d620/d650/d6d0/d738`, `FUN_0015d550`, `FUN_00152930/29f0/2ca8`, `FUN_00152d38`, `FUN_0015c720/c790` |
| Camera helpers | `FUN_00160b20`, `FUN_00160d18`, `FUN_00154fb0` |
| HUD | `FUN_00291af0` (score digits), `FUN_00292320`, `FUN_00293320` (star), `FUN_0028fdd8` (lead), `FUN_00294388/5370` (streak blow/refresh), `FUN_0010fe90` (Performer) |
| Quickplay defaults | `FUN_00126828` (venue/outfit/guitar from `songs.dtb`) |

Port files to touch: `port/src/game.blood`
(`draw_gameplay, ghost_note_pass, draw_gem, draw_note_tail,
lane_edges, highway_half_width, perspective_y, draw_rock_meter,
draw_score_hud, draw_background`), `port/src/draw.blood`
(`perspective_fraction`, add textured-trap fill),
`port/src/orig/translated_00.blood` (projection helpers next to
`track_lane_render_x`), asset build (`tools/build_ui_assets.py` /
`build_assets.sh` for the surface atlas — **not** in this docs-only
change).
