# Milo scene-graph findings (UI/HUD/track renders)

Per-screen results from `tools/milo_scene.py` (see
`docs/milo_scene_graph.md` for the format).  All coordinates below are
Harmonix world units: **X right, Y forward (depth, camera at −Y), Z up**,
screen space 640x480 centred on the origin unless stated otherwise.
Example renders (not committed) were written to `/tmp/milo_renders/`:
`bars.png`, `splash.png`, `main.png`, `sel_song.png`,
`sel_song_quickplay.png`, `loading.png`, `endgame.png`, `sel_venue.png`,
`sel_difficulty.png`, `career.png`, `button.png`, `hud_hud.png`,
`hud_crowd_meter.png`, `hud_star_meter.png`, `hud_score_display.png`,
`hud_streak_display.png`, `track.png` (perspective), with matching
`<name>.json` dumps.  Regenerate with e.g.:

```bash
python3 tools/milo_scene.py expanded/ui/gen/splash.milo_ps2 \
    --json /tmp/splash.json --render /tmp/splash.png
python3 tools/milo_scene.py expanded/hud/gen/score_display.milo_ps2 \
    --bounds auto --render /tmp/score.png
python3 tools/milo_scene.py expanded/track/gen/track.milo_ps2 \
    --project perspective --render /tmp/track.png
```

Validation: all 170 files under `ui/gen` + `hud/gen` + `track/gen` parse
with **zero object parse errors** (49 warnings, mostly track gem-mat
extra tail strings; animations are now decoded — see the Animation
addendum below and `docs/milo_animation_format.md`).

## Global constants

* UI camera (`meta.cam`/`ui.cam`/`splash.cam`): at `(0,-768,0)`,
  identity axes, tail `400 / 1000 / 0.602416 / … / 0.02` — frames
  633x475 at Y=0, i.e. the 640x480 UI space.  `bars.milo_ps2` is the
  calibration file: one 640x480 colour-bars quad, `splash.cam` as above.
* Wall/poster pattern (splash, main, loading, sel_difficulty, career,
  endgame): brick wall quad `1600x1040` world (`main_wall.mesh`
  275 verts/480 faces, X[-800,800] Z[-520,520], Y=2, UV repeat 4x3 via
  `mm_brick03.mat`), a `2000x1440` light-glow quad behind everything
  (`light.mesh`, Y=-2, UV -0.5..1.5, mat colour (0,0,0.04,0.8/0.5/0.7)),
  a centred poster quad ~552x460 (`splash_poster.mesh`
  X[-276,276] Z[-222,238], Y=0) held by two masking-tape quads at the
  top corners (e.g. tape5 X[216,300] Z[185,255], tape1 X[-301,-209]
  Z[177,267]).
* HUD odometer digits are 18.3x32.6 world quads on a 22.6x32.6 pitch
  (see score_display below); digit colour comes from the mat
  `color_a` (0,0.75,1,1) over a black mask texture.

## Per-screen findings

### `ui/gen/bars.milo_ps2` — exact render

RndDir with one SMPTE-bars quad (`harmonix_splash.mesh`, world
X[-320,320] Z[-240,240], UV 0..1), `splash.view` group, `splash.cam`
above.  Renders pixel-perfect.  This proves the transform block,
vertex layout (pos/normal/colour/UV), indices and UV orientation.

### `ui/gen/button.milo_ps2` — template only

`RndDir(button)`: `button.mat` (no texture, colour (0.5,0.5,0.5,1)),
`button.txt` Text (“TEST”, font `impactor.font`, colour 0.9 grey,
size 30, at origin), `button.tnm` TransAnim.  No meshes — the render
is just the word TEST.  This file is the canonical small example for
Mat/Text/TransAnim layouts.

### `ui/gen/splash.milo_ps2` (PanelDir, 19 objects) — exact render

* Groups: `splash.view` (identity) with children
  `[main_wall, splash_poster, splash_press_start.lbl, splash_legal.view,
  cp_maskingtape5, cp_maskingtape1, light]`; `splash_legal.view` is a
  rotated/scaled sub-group (scale ~0.9/0.8) containing `splash_legal.lbl`.
* Poster `splash_poster.mesh` (25 verts, multi-quad sheet, UV 0..1 over
  the whole sheet) centred as above; wall as in Global; tapes at both
  top corners (note TOC typo `cp_masktingtape5.tex`, mat correctly
  references it).
* `splash_press_start.lbl`: font `rokk`, box 400x18, text token
  `splash_anybutton` (localised “press any button” in game), world
  T=(0,0,-115), colour (0.9,0.9,0.9,1).
* `splash_legal.lbl`: font `helveticablackcondensed`, box 550x80,
  scale 0.68, text token `splash_legal`, world T≈(1,0,-164),
  colour 0.753 grey — the small-print paragraph at the poster bottom.
* Render is faithful (poster, tapes, brick wall, light glow).

### `ui/gen/main.milo_ps2` (PanelDir, 42 objects) — render with templates

* Poster `mainmenu.mesh` X[-268,268] Z[-225,225] (Y=-1), wall/light as
  Global, tapes top corners, stickers/flyers sheets (`mm_stickers1.mesh`
  geometry, X[60,300] Z[-186,24]; `mm_flyers1/2`, `mm_stickers2` are
  vc=0 rep instances of it) peeking at the poster edges.
* Buttons (`main_buttons.view` at (0.5,0,-116), font `impact`, box
  height 15): world Z positions career 16.9, quickspin -13.5
  (text token `QUICK_PLAY`), multiplayer -43.8, tutorial -74.2
  (“TRAINING”), options -104.6; widths 310/320/310/290/270.  These are
  the real menu items, readable in the render.
* Template texts `song.text` “SONG” (-5,0,20), `venue.text` “VENUE”
  (4,0,88), `difficulty.text` “DIFFICULTY” (-10,0,-41) (font empty,
  |Z axis| 22) and the hidden cheat label `mm_msg.lbl`
  (“CHEAT ACCESSED: NAME OF CHEAT.”, font `cutout`, box 400x40 at
  Z=103.6, over `mm_msg_box.mesh` X[-160,160] Z[24,184]) overlap the
  buttons in a static render — they are not visible together in game.

### `ui/gen/sel_song.milo_ps2` / `sel_song_quickplay.milo_ps2`

* `ss_bigwall.mesh`: huge quad X[-680,680] Z[-3960,1140]
  (`ss_bigwall.mat` UV repeat 3x12, amp/rock texture), group
  `ss_paper.view` at Z=-310 lists it first, then the setlist pages.
* Setlist pages are vc=0 rep instances of `setlist1.mesh`
  (quad local 600x600, world X[-300,300] Z[-610,-10] for page 1):
  `setlist1..5.mesh` + `setlist_top.mesh` (external texture
  `setlist_top.tex` from `ui/image/og/eng/gen/setlist_top.milo_ps2`,
  drawn as the “Setlist” header sheet).  Pages stack at the same rest
  pose; the song list itself is a `UIList` (`ss_song.lst`, rev 2, body
  not decoded) populated by `list_song.milo_ps2` Text templates
  (`list.txt` “TONIGHT I'M GONNA ROCK YOU TONIGHT” at (-263,0,-30),
  box width 320, size 26, font `dyingmarker.font`; stars/score/header
  templates at X 48/250/-294).
* Quickplay adds `doodle1..12.mesh` margin doodles at large negative Z
  (a long scrolling paper, Z down to -2972) — only doodle1/doodle9 are
  near the viewport at rest.
* Static render therefore shows wall + header sheet + lined page, but
  no song titles (UIList/runtime) and no scroll offset.

### `ui/gen/loading.milo_ps2` (PanelDir, 35 objects)

* Chalkboard wall `load_wall.mesh` X[-600,600] Z[-390,195] (275 verts),
  winged-cassette logo centre-left: `tape.mesh` X[-194,-89] Z[-70,2],
  wings `wing1/2.mesh` either side, all animated by
  `tape.tnm`/`wing1.tnm`/`wing2.tnm` targets.
* `loading_word.mesh` (external texture `loading_word_gw2.tex` from
  `ui/image/og/eng/gen/loading_word.milo_ps2`) at
  X[-246,-17] Z[-186,-54], rotated ~30°, animated by
  `loading_word.tnm` (11 keyframes) + `loading_word.mnm` (MatAnim).
* `ready.mesh` (“get ready” flash quad) X[-241,-37] Z[-118,26].
* `tip.lbl`: font `dyingmarker`, box 280x350, scale 0.9, colour
  (0.82,0.82,0.82,1), world T=(-12,0,-32), literal tip text (the HDTV
  lag tip; other tips are in `loading.dtb`).  Render wraps it in the
  280-wide box; exact in-game position/line breaks are runtime layout.

### `ui/gen/endgame.milo_ps2` (PanelDir/NewPanelDir, 51 objects)

Newspaper results screen, all `[proven]` positions from JSON:

* `me_wall.mesh` cinderblock X[-720,720] Z[-300,300];
  `me_newspaper.mesh` X[-306,259] Z[-213,246] (512² newspaper texture);
  `newspaper_logo.mesh` X[-230,116] Z[152,230], Y=-1.1 (external
  `newspaper_logo_gw.tex`, black-mask logo).
* `winner_photo0.mesh` X[-267,-62] Z[-157,48] — texture is the
  embedded-but-unnamed 128x128 4bpp record; renders as a halftone
  placeholder (the band photo is composited at runtime).
* Labels (font, world T): headline `endgame_headline.lbl`
  “LIVELY SET FROM _________ AT BATTLE OF THE BANDS” (clarendon,
  (-30,0,119)); song/artist `endgame_song_data.lbl` (clarendon,
  (-30,0,66)); stars `endgame_review_data.lbl` `***__` (font `stars`,
  (7,0,36)); percent label/data at (84,0,-10)/(91,0,-39) with empty
  `percentbar_p1` mat over a black `percentbar_p1.mesh` quad
  X[89,192] Z[-51,-23]; score label/data (8,0,-72)/(11,0,-88);
  difficulty (146,0,-68)/(150,0,-84) “Difficulty/EXPERT”;
  streak (-160,0,-170) “10 Note Streak!”.
* Buttons `me_continue.btn` “CONTINUE” (192,0,-144) and
  `me_morestats.btn` token `MORE_STATS` (190,0,-168) over
  `newspaper_buttons.mesh` (rep instance of `winner_photo0.mesh`
  geometry).  Render is recognisable; button glyph sizes are
  over-estimated (see unknowns).

### `ui/gen/sel_venue.milo_ps2` (121 objects) — animated map, partial

A 3D venue-map carousel, not a flat poster: venue quads are placed at
large negative Z/Y (e.g. `sv_venue_battle.mesh` world
X[-240,251] Y[-283,-240] Z[-3218,-2805]; `sv_map1.mesh`
X[-300,300] Y[-291,-229] Z[-3298,-2702]; `sv_wall.mesh` X[-1185,1215]
Y[-292,88] Z[-3318,302]), plus banner quads per venue group
(`sv_battle.view`, `sv_arena.view`, …) and 8 `BandButton`s (font
`hand`) whose saved world translations are all near (±40..90, 0, 3) —
they are repositioned by the carousel animation (`TransAnim` x9,
`MatAnim` x8 in the TOC).  Static ortho render stacks map+banners at
the centre; a faithful render needs TransAnim evaluation and the
venue camera.  Button texts include literal “Toxic Summer Tour”,
“basement”, “theatre”, “arena” and tokens `small_club`/`big_club`.

### `ui/gen/sel_difficulty.milo_ps2` (27 objects)

Poster `poster.mesh` X[-290,290] Z[-232,232] on brick wall, tapes at
top corners.  Difficulty buttons in per-difficulty groups
(`sd_diff1..4.grp` under `sd_buttons.view` at (-53,0,90), font
`cutout`): easy (-30,0,159) 140x50, medium (-41,0,129) 155x50,
hard (-36,0,96) 165x50, expert (-61,0,66) 150x50 — world spacing ~31
but box height 50, so box height is not glyph height (render
overlaps; in-game glyphs are smaller and the focused one scales).
Help label `sd_select.lbl` token `sd_help` at (-73,0,-83),
helveticablackcondensed, box 90x80.

### `ui/gen/career.milo_ps2` (39 objects)

Poster `poster_bottom.mesh` X[-282,282] Z[-218,222] on brick wall with
tapes.  Labels: band (“YOUR BAND”, tapeworm, (-44,0,136)), character
token `cm_char_title` + “CLIVE WINSTON” (clarendon/tapeworm,
(-50,0,135)/(-48,0,110)), guitar title token + “GUITAR” + “GUITAR
SKIN”, career token `CM_CAREER_TITLE` + “MEDIUM”, cash token +
“300”.  Buttons (font `impact`, bottom-right column):
`CM_PLAY_LIVE_SHOW` (128,0,-73), `CM_SELECT_CHARACTER` (136,0,-103),
`CM_SEL_GUAR`→`CM_SEL_GUITAR` (144,0,-133), `CM_UNLOCK_SHOP`
(146,0,-164).  Token texts are drawn verbatim in the render.

### `hud/gen/score_display.milo_ps2` (BandScoreDisplay, 33 objects) — exact standalone

Odometer frame `score_num_frame.mesh` world X[-78,78] Z[21,63]
(UV v 0.185..0.804 crop of the 256x128 frame texture), six digit
quads 18.3 wide on a 22.6 pitch, Z[24.4,57.0], X centres
-61.4,-39.0,-16.7,14.8,37.5,60.0.  Digit materials:
`score_num_1/2` use `score_none.mat` (blank), `_3`→`score_3.mat`,
`_4`→`score_7.mat`, `_5`→`score_6.mat`, `_6`→`score_8.mat` — i.e. at
rest the display reads “  3768” (leading blanks), matching the render.
Digit textures are black masks; mat colour (0,0.75,1,1) tints them
light blue (renderer heuristic, visually correct).  Group
`hud1_score_meter0.view` is the parent; the whole display is placed
in the HUD by `hud.milo_ps2` at runtime.

### `hud/gen/streak_display.milo_ps2` (BandStreakDisplay, 89 objects)

Multiplier odometer analogous to score_display: `score_shell.mesh`
frame X[-108,106] Z[-85,83], `score_mult_frame` X[-43,43] Z[-72,-8],
`x`/`4` digit quads (`score_mult_3` mat `score_x.mat`,
`score_mult_2` mat `score_4.mat` → “x4” at rest), and a ring of
`score_streak_*.mesh` pips (vc=0 rep instances of `score_streak_1.mesh`,
23 verts) around the shell.  Render (auto bounds) shows the “x4”
frame with green/grey streak pips; pip lit/unlit state is runtime.

### `hud/gen/star_meter.milo_ps2` (BandStarMeterDir, 93 objects) — partial

Star-power tube assembly: horizontal tube glow
`amp_tube_glow.mesh` X[-97,112] Z[30,118] (Y≈-31), chrome end caps
(`amp_chrome_base/top`), glass tube (`amp_glass.mesh`, negative-U
window), inside bar/path, and four lightning quads top/bottom
(`lightning_top/bot_01..04_0.mesh`, mats cross-wired in the file,
e.g. `lightning_bot_04_0` uses `lightning_top_02_0.mat`).
Auto-bounds ortho render is a recognisable blue tube but the
3D amp parts (depth Y -40..+24) overlap without perspective;
`--project perspective` needs the file's internal cam framing.

### `hud/gen/crowd_meter.milo_ps2` (BandCrowdMeterDir, 89 objects) — partial

Rock-meter gauge: `rock_frame.mesh` X[-122,118] Z[-138,42] (225 verts,
Y≈-20..0), face `rock_face_2d.mesh`, “ROCK” sign quad
`hud_rock_2d.mesh` X[-95,96] Z[-116,-24], needle
`rock_needle.mesh` X[-11,88] Z[-128,-1] (rotates at runtime),
traffic-light quads (red/yellow/green, front/back pairs at
Y≈-2.9/-11.7), and a no-texture `meter_fire.mesh` quad
X[-214,174] Z[-134,156] at Y≈40 (flame glow plane behind the gauge —
rendered grey; per-vertex colours/animation not decoded).
Internal cam `better.cam` tail (50/10000/0.602) at (-293,-1165,94)
is for the meter's own 3D framing, not the HUD screen cam.

### `hud/gen/hud.milo_ps2` (PanelDir hud.dir, 218 objects) — partial composite

Contains hud1/hud2/hud3 sub-views (1P/2P/band variants of score,
streak, crowd and star meters) plus `ui.cam` (at (47,-868,-16),
tail 400/1000/0.602) and `ui1.cam`.  Score shells/digits appear in
tilted HUD space (world Y varies per-vertex, e.g.
`score_num_frame.mesh` X[-276,-198] Y[-37,28] Z[-144,-116]), so flat
ortho projection foreshortens them; the gauge shells at the top of
the render (PLAYER 1 / PLAYER 2 / BAND SCORE texts, rokk.font,
size 12) are the crowd-meter shells borrowed by rep geometry.
`youwin.mesh` is a 400x196 centre quad (X[-200,200] Z[-158,38],
external texture `youwin.tex` found in
`hud/textures/og/eng/gen/you_rock.milo_ps2`) — the “YOU ROCK” splash
shown at song end.  `hud.view` group has the `loop TRUE` block
anomaly (see scene-graph doc §3).  A faithful HUD render needs the
correct sub-view selection (1P vs 2P), perspective cam and animation
state; the JSON dump has every object's exact transform for that.

### `track/gen/track.milo_ps2` (PanelDir, 504 objects) — perspective only

Highway scene: `track.cam` at (0.2,-63.2,17.9), axes X=(1,0,0),
Y=(0,0.993,-0.114) forward/down, Z=(0,0.114,0.993) up, tail
50/250/0.410139.  `--project perspective` renders the highway
trapezoid converging to the horizon (surface/rails/lane lines, gems,
lightning effects); texture interpolation is affine-approximate and
the centre “smash lightning” quads dominate at rest pose.  Gem mats
have the longer second-string tail (see scene-graph doc §5).
Orthographic X/Z projection is meaningless here (highway extends in
depth Y) and is only kept for structure dumping.

## What remains unknown / blockers

1. **Animations**: TransAnim/MatAnim/AnimFilter bodies are now decoded
   and evaluable (`tools/milo_anim.py`, `docs/milo_animation_format.md`);
   UIList remains partial (raw tail preserved) and ParticleSysAnim/
   MeshAnim/EnvAnim bodies, `""`-target ownership, the Anim header
   hdr_b/hdr_c semantics and the trailer flag byte are unresolved.
   Animated reference renders are in `/tmp/milo_anim_renders/`.
2. **Mat tail semantics**: blend mode, shading model and most header
   slots are recorded verbatim but unnamed.  `color_a` semantics are
   inferred (multiply tint + black-mask foreground heuristic works
   for score digits and the newspaper logo, but e.g. `light.mat`
   colour (0,0,0.04,0.8) is probably an additive-glow tint, and
   `percentbar` black is a flat quad — blend modes must come from
   the header flag bytes at +33..36 once the RndMat load
   (`FUN_003d5650`) field order is fully traced).
   UV repeat from header floats [8]/[12] is inferred from values
   (4x3 brick, 3x12 bigwall) — renders confirm it visually.
3. **Mesh remainder section** after the main indices (strip section):
   length formula for simple cases is known
   (21 + 2*vertex_count + 8k), internal fields are not decoded; not
   needed for rendering from the main index buffer.
4. **Mesh block-after-parent floats** (the ~25-byte block, 24 vs 25
   bytes): contains a rev-3 header and 4 floats whose meaning
   (bounding radius? hashes?) is unknown; parser skips it by locating
   the material string.
5. **Group header field at +17** (often a float-looking value) and
   the PanelDir/RndDir root-tail property lists: recorded, not
   interpreted.  Root tail strings do give the external cam/env
   references (`meta.cam`, `ui.cam`, `*.env`) per screen.
6. **Text layout**: BandLabel tail x/y fields, align-flag encoding,
   BandButton linked-button semantics, and glyph sizes (BandLabel
   box height ≠ glyph height; sel_difficulty buttons are the clear
   example) are runtime layout done by the engine's label/button
   classes.  Font glyph metrics (rev 15 Font segments, see
   `docs/milo_ps2_format.md` §5) are still not decoded, so text is
   drawn with a system font at the world translation.
7. **Visibility/templates**: several objects are pose templates or
   hidden-by-default (main.milo SONG/VENUE/DIFFICULTY texts, cheat
   label, duplicate HUD messages with zero world matrices, unused
   digit/pip instances).  Static renders draw everything; Blood
   implementers should use the JSON hierarchy + `.dtb` panel
   definitions to decide what is shown.
8. **Perspective texture interpolation** in `--project perspective`
   is affine per-triangle (no perspective correction, no clipping
   at near/far); track renders are structural, not pixel-faithful.
9. **Sub-Dir embedding**: `hud.milo_ps2` contains BandScoreDisplay /
   BandCrowdMeterDir etc. as TOC objects whose meshes live in their
   own milo files; rendering hud.milo alone does not embed those
   sub-scenes (their standalone renders above cover them).

## Animation addendum (TransAnim/MatAnim/AnimFilter/UIList decoded)

Full layouts, evaluation semantics and per-screen script references:
`docs/milo_animation_format.md`.  Parsers are in `tools/milo_scene.py`;
evaluation/animated rendering in `tools/milo_anim.py`
(`--list-anims`, `--dump`, `--eval-target`, `--render-out --frames`).
All 277 TransAnims and 173 MatAnims in ui+hud+track parse exactly;
keys are absolute local poses (linear + quaternion slerp, duplicate
times = authored holds/steps).  Animated reference renders (not
committed) are in `/tmp/milo_anim_renders/`:
`loading_f0/7/14/25.png` (wings flap, tape bobs, word tex swaps),
`venue_f1/4/7.png` (auto-bounds strip; needs external venue camera),
`crowd_f0/33/66/100.png` (needle sweeps, lights change),
`hudslide2_f0/260/480.png` (meters slide in over the 480 timeline),
`selsong_f0/35/70.png` (setlist paper scrolls 2800 units),
`splash_f0.png` (static — splash.milo has no anim objects; script
animates splash.view 0–100 over 3.333 s), `star_f0/18.png`,
`track2_f0/720/1440/2025.png` (extend_track cam move + shake range).

Headline per-screen values (details in the format doc §8):

* **loading**: `animate_forever_30fps` on flyingtape2.grp +
  loading_word.grp (30 fps forever); tape filt scale 1.35 end 20,
  wing filts scale 1.35 start −8 end 20, loading_word filt end 24,
  loading_tweak (MatAnim) end 10 with tex gw@0/gw2@5/gw@10.
* **sel_venue**: `venue_anims.grp` frame = venue index+1 (1 battle …
  8 stone); script animates dest frame over
  `VENUE_MAP_SCROLL_SEC=0.3` s (kTaskUISeconds).  Banner centres and
  highlight colour pulses (dim→white→dim at centre±0.25) per frame
  are tabulated in the format doc.
* **sel_song**: `(sel_song.view set_frame selected_pos +
  num_headers)`; `ss_songlist.tnm` trans (0,0,0)@0 → (0,0,2800)@70.
* **HUD**: `meters_slide_in.view` set_frame 0 / `METER_END_FRAME`
  480, animate period 0.5 s at 1.8 s into track extend; crowd
  needle frame 0–100 (±38° about Y) shared with red/yellow/green
  light MatAnim keys at 33/66; message bounce scale pop
  0.001@0 → 2@6 → 1.5@8 with exit slide @39–48.
* **track**: extend timeline 0–1920 in 1 s; star-power kick
  range 2000–2025 period 0.8 s (`extend_track_normal.tnm`, cam
  trans @0 y+64 → @1440 rest); gem_smasher pop z 0.71@1;
  star spin 0–100; explode debris 101 keys @0–100.
* **endgame**: receipt_on filt scale 0.05 (20× slow slide-in),
  receipt_scroll dest = 2·num_data on hold (units UISeconds).
