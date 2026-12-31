# `.milo_ps2` animation/controller data

Decoded for the GH2 PS2 UI/HUD/track files (`expanded/ui/gen`,
`expanded/hud/gen`, `expanded/track/gen`) and cross-checked against the
engine/script data on disc (`*.dtb` panel scripts via `tools/dtb.py`,
class editor definitions in `expanded/dotdot/.../rnd_objects.dtb` and
`expanded/ui/gen/ui_objects.dtb`, enum constants in
`expanded/dotdot/.../config/gen/macros.dtb`).  Parsers live in
`tools/milo_scene.py` (`parse_transanim`, `parse_matanim`,
`parse_animfilter`, `parse_uilist`, wired into `parse_scene`);
evaluation and animated rendering live in `tools/milo_anim.py`.
Static scene layouts are in `docs/milo_scene_graph.md`; this document
covers only the animation/controller bodies and how scripts drive them.

Statements are **[proven]** when verified against every relevant file
(and, where noted, the binary/script semantics) and **[inferred]** /
**[unknown]** otherwise, following the convention of the scene-graph
docs.

Validation: **all 277 TransAnims and all 173 MatAnims in ui+hud+track
parse exactly to their segment ends** with the layouts below; all 170
files parse with zero object errors (warnings dropped 326 → 49, the
rest are the pre-existing track gem-mat tail notes).

## 1. Shared Anim header

`Group` (rev 12) is an `Anim` (`(Group (superclasses Anim Draw Trans)`
in rnd_objects.dtb: "group of objects to which to propagate animation
and messages"), as are TransAnim/MatAnim/AnimFilter/EnvAnim/
ParticleSysAnim/MeshAnim/LightAnim/CamAnim.  Every Anim-derived
segment starts:

```
+0   u32  revision (6 TransAnim, 7 MatAnim, 1 AnimFilter, 12 Group, ...)
+4   Object base (u32, string, u8 -- 13 bytes total incl. revision)
+13  u32  4                      (Anim sub-revision; 4 in all samples)
+17  f32  hdr_b                  [see below]
+21  u32  hdr_c                  [see below]
+25  ... subclass body
```

For Group the transform block follows at +25 (see scene-graph doc §3);
for the anim classes the subclass body follows directly.

* `hdr_c` ∈ {0,1,2} for TransAnim (241×1, 23×0, 13×2), MatAnim
  (154×1, 11×2, 8×0) and Group (564×1, 120×0, 7×2) in ui+hud+track.
  That is exactly `ANIM_ENUM` from macros.dtb:
  `kAnimRange=0, kAnimLoop=1, kAnimShuttle=2` **[inferred]**.
  Counter-examples to a naive "period = max key time, wrap modulo"
  reading exist (venue frame 8 and HUD slide-in frame 480 must hold
  their end poses; see §3), so scripts/filters, not hdr_c alone,
  decide wrapping in practice.  AnimFilter hdr_c is 3 in four
  side-rails filters in track.milo (`side_rails_*.filt`, floats
  `[15,0,0,15]`) — outside ANIM_ENUM **[unknown]** (possibly a PS2-only
  fourth type, or the field is not type for filters).
* `hdr_b` is a float that is often 0 (153/277 TransAnims), 480 (63,
  all HUD slide-ins), 100, 8.25 (all sel_venue anims) or a fractional
  value shared by every anim in a group (7.990723… for most of
  loading.milo, 342.161468…/1278.565673… for star_meter filters,
  37.525638… for most crowd_meter filters).  Two readings fit parts of
  the data and neither is fully proven **[unknown]**:
  (a) *period* in anim-frame units — fits slide-ins (480 = max key
  time = `METER_END_FRAME`), sel_venue (8.25 s ≈ max key 8.0) and
  receipt_on (1.0 = max key);
  (b) *saved current frame* (editor scrub position) — fits shared
  fractional values across unrelated anims in one file, values beyond
  the key range (star filters 342… with target keys ≤26), and
  loading_word (7.990723 with keys 0–25 would be a nonsensical period).
  AnimFilter's editor `period` property (rnd_objects.dtb:
  "Alternative to scale, overridden period of target animation",
  with `scale` read-only when period ≠ 0) suggests a period is stored
  *somewhere* for filters; the filter body itself stores scale/start/
  offset/end (§5), so hdr_b is the only candidate slot.
  The evaluator in `tools/milo_anim.py` therefore does **not** use
  hdr_b: direct evaluation clamps to the key range, and looping is
  applied only by AnimFilter mapping or explicit script
  range/period mapping (§3).  Port implementers should do the same
  until the engine Anim load is traced in the decompilation.

`RATE_ENUM` (macros.dtb) is `k30_fps=0, k480_fpb=1, k30_fps_ui=2,
k1_fpb=3` (Anim editor exposes only `rate`); where the rate is stored
in the file was not located (candidates: the TransAnim trailer flag
byte, §2) **[unknown]**.  In practice GH2 scripts almost always supply
`(range …) (period …) (units …)` explicitly, which overrides rate —
that mapping is proven from the .dtb scripts (§8).

## 2. TransAnim (rev 6) **[proven layout]**

```
+0   rev 6, Object base, Anim header (u32 4, f32 hdr_b, u32 hdr_c)
+25  string  target_path   object name in the same Dir, or ""
+..  u32     rot_count
+..  rot_count   x 5xf32:  quat x, y, z, w, time
+..  u32     trans_count
+..  trans_count x 4xf32:  pos x, y, z, time
+..  string  name_str      usually the anim's own TOC name
+..  u8      flag          0/1 [unknown; not scale-enable: button.tnm flag=0 with 5 scale keys]
+..  u8      0 (pad)
+..  u32     scale_count
+..  scale_count x 4xf32:  scale x, y, z, time
+..  3 bytes 0x00 (trailing, all samples)
```

* Key times are in the anim's own frame units (seconds in sel_venue,
  30 fps frames in loading, abstract 0–480 timeline in HUD slide-ins,
  0–1920 track timeline / 2000–2025 extend range / 0–100 effects in
  track.milo) — the unit is set by whoever plays the anim (§8), not by
  the file.  Times within each channel are non-decreasing **[proven,
  all 277]**.
* Quaternions are unit (x,y,z,w), w last **[proven: norms = 1]**.
  Sign flips occur at loop seams (identity as (0,0,0,-1) then
  (0,0,0,1)); the evaluator sign-aligns before slerping.
* **Keys are absolute local poses** of the target **[proven]**: e.g.
  `loading_word.mesh` rest local T (−3.095,0,29.880) lies inside its
  trans-key range (−4…−1, 0, 28…31) and its rest X axis angle (30°)
  matches the key quaternions; `sv_map.view` rest local
  (0,−260,−3000) equals the frame-8.0 key; `hud1_score_meter0.view`
  rest local (−236.769,−4.36,−157.663) equals the frame-480 slide-in
  key; `track.cam` rest local (0.197,−63.218,17.942) equals the
  frame-1440 extend key; `gem_smasher.mesh` rest local z 0.001426
  equals its t=0/5/100 keys (0.0014).  Missing channels fall back to
  the target's rest local (position / rotation from axis directions /
  axis lengths as scale) **[proven by construction against rest]**.
* Duplicate and near-duplicate times are the authoring idiom for
  holds and steps: pairs like (4.9999, A), (5.0, B) give a hold on A
  then a near-instant jump to B under plain linear interpolation.
  The engine interpolation is therefore modelled as **linear
  (position/scale) + slerp (quaternion)** between successive keys,
  clamped outside the key range **[inferred — no spline tangents are
  stored anywhere in the body]**.
* `name_str` usually equals the TOC name but 49/277 TransAnims in
  ui+hud+track carry a *copied* name (e.g. `hud2_message0.tnm` →
  `"hud1_message0.tnm"`, `smash_flamelight_bonus.tnm` →
  `"smash_flamelight_normal.tnm"`, main.milo's anim named `"1"`).
  Engine lookup by internal name would collide on these; TOC names
  are authoritative for tooling **[proven mismatch list in dumps]**.
* Empty `target` ("") anims exist (button.tnm, load_light.tnm,
  star_slide_in*.tnm, peak_shake.tnm, hud3_message*.tnm with no keys).
  Semantics are presumably "the owner/parent object" (button.tnm is
  the BandButton focus template, §7) **[unknown]**; the renderer
  skips them and records a warning-free dump entry.  `peak_shake.tnm`
  (trans jitter ±2 over 0–30, target "") is presumably driven on the
  crowd-meter group by its filter (§5).

## 3. Playing an anim: frames, ranges, periods, units

Scripts (`.dtb`) drive anims with HMX task calls of the form
`(obj animate (range a b) (period P) (units U))`,
`(obj animate (dest frame) (period P) (units U))`,
`(obj set_frame f)`, `(obj animate (loop a b) (units U))`.
`units` is a `TASK_UNITS` enum (macros.dtb): `kTaskSeconds=0,
kTaskBeats=1, kTaskUISeconds=2, kTaskTutorialSeconds=3`.
Semantics **[proven from script values]**:

* `animate` interpolates the object's frame from `range` start to end
  (or current frame to `dest`) over `period` in the given units;
  the anim timeline frame at elapsed time t is
  `start + (t/period)·(end−start)`.  Key times are in that abstract
  frame space, so e.g. HUD slide-ins (keys 0–480) play in 0.5 s,
  splash.view (range 0–100) in 3.333 s, and the venue map (frames
  1–8) steps one venue per 0.3 s task.
* Constants (defined in the .dtb files themselves):
  `FOREVER_PERIOD=604800`, `FOREVER_30FPS=18144000` (system_script.dtb;
  ratio exactly 30 — "forever at 30 fps"), `VENUE_MAP_SCROLL_SEC=0.3`
  (career.dtb), `METER_END_FRAME=480` (hud_panel.dtb),
  `TRACK_END_FRAME=1920` (track_panel.dtb).
* `animate_forever_30fps(panel, obj)` =
  `(obj animate (range 0 FOREVER_30FPS) (period FOREVER_PERIOD)
  (units kTaskUISeconds))` — the frame advances ≈30 units/s forever;
  wrap behaviour comes from the anim's filter/loop type.
* Group frames propagate to child anims/filters: a Group's children
  may include TransAnim/MatAnim/AnimFilter objects directly
  (`venue_anims.grp`, `meters_slide_in.view`, `flyingtape.grp`,
  `loading_word.grp`).  Setting/animating the group's frame sets each
  child's frame (through its filter, §5).
  Direct `set_frame` calls in scripts are the ground truth for most
  screens (§8).

## 4. MatAnim (rev 7) **[proven layout]**

```
+0   rev 7, Object base, Anim header
+25  string target_mat, string name_str
      then six count-prefixed channels, keys end with f32 time:
  ch1 u32 n; n x 5xf32  diffuse colour RGBA + time      [inferred]
  ch2 u32 n; n x 2xf32  alpha value + time              [inferred]
  ch3 u32 n; n x 4xf32  tex-offset  (u, v, ?, time)     [inferred]
  ch4 u32 n; n x 4xf32  tex-scale   (x, y, z, time)     [inferred]
  ch5 u32 n; n x 4xf32  tex-rotation (x, y, z, time)    [inferred]
  ch6 u32 n; n x (string tex_name, f32 time)            [proven]
```

Brute-force check: strides (5,2,4,4,4)+tex parse **all 173 MatAnims**
exactly with monotonic times in every channel — no other stride
combination does.  Channel semantics from values:

* ch1 colour: e.g. `highlight_arena.mnm` (0.27,0.35,0.47,1)@6.75 →
  (1,1,1,1)@7.0 → dim@7.25 (venue highlight pulse);
  `flame_color.mnm` yellows; `score_colors.mnm` digit colour cycle
  ending at (0,0.75,1,1)@4, matching `score_digit.mat`'s colour.
  The alpha slot is a float in 223/257 keys, but 34 keys carry tiny
  denormal patterns (u32 0x403 ×24, 0x111 ×8, …) — read as ≈0.
  Those anims (side_rails_none, multi_hud_logo first keys,
  surface_flash_2x first key) plausibly intend alpha 0 **[unknown —
  possibly uninitialised editor memory]**.
* ch2 alpha: `amp_tube_glow.mnm` (1@0 → 0.5@15), `sp_glow_out.mnm`
  (0@1 → 1@50 → 0@100).
* ch3 tex-offset: `track_surface.mnm` (0,0,0)@0 → (0,−1,0)@100 —
  the highway texture scrolls exactly one tile; `amp_inside_star.mnm`
  (−0.4,0,0)@0 → (0.5,0,0)@100.
* ch4 tex-scale: `gem_bonus_spark2.mnm` (5,5,5)@0 → (0.5,0.5,0.5)@15;
  `gem_bonus*.mnm` single identity key (1,1,1)@0.
* ch5 tex-rotation: angles in radians, one component at a time —
  `gem_bonus.mnm` x: 0@0 → −π/2@25 → −2π@200 (step 25);
  `gem_glow.mnm` z: +π/2 per 25; `gem_bonus_spark1.mnm` z: +π/2 per 5
  (0@0, π/2@5, π@10, 3π/2@15); `gem_2.mnm` (−3.84, 2.094, 0)@0 →
  (−31.42, 2.094, 0)@200 (x decreases 4.4π over 200, y = 120°
  constant).
* ch6 texture swap is **stepped** (last key with time ≤ frame):
  `loading_word.mnm` gw@0 → gw2@5 → gw@10;
  track `lightning_*.mnm` lightningB_01…08 at 0,3,6,…,21;
  star_meter `lightning_top_01_0.mnm`
  final@0 → 01_01@6 → 01_02@9 → 02_03@12 → 02_04@15 → final@18
  (its filter end is 18).
* Empty target (gem_glow.mnm targets "") **[unknown owner]**.
  Colour/alpha/offset/scale are applied by `tools/milo_anim.py`;
  tex-rotation is dumped but not rendered (UV rotation not
  implemented in the reference renderer).

## 5. AnimFilter (rev 1) **[proven layout]**

Editor definition (rnd_objects.dtb): `anim` (target animatable),
`start`, `end`, `offset`, `scale`, `period`, `type` (ANIM_ENUM).

```
+0   rev 1, Object base, Anim header (hdr_b = period slot [inferred], hdr_c = type)
+25  string target_anim (may be "" or a Group name)
+..  f32 scale, f32 start, f32 offset, f32 end
+..  u32 tail_a (usually 1), u32 tail_b (0)
```

Filtered frame **[inferred]**:
`tf = offset + group_frame * scale`, then wrapped into
`[start, end]` per hdr_c (1 loop / 0 clamp / 2 shuttle).
Scale is the speed multiplier ("Multiplier to speed of target
animation"); when hdr_b (period) is non-zero the stored scale is the
derived/read-only value in the editor.

Examples (loading.milo, all hdr_c=1 loop):

| filter | scale | start | offset | end | target |
|---|---|---|---|---|---|
| tape.filt | 1.35 | 0 | 0 | 20 | tape.tnm (keys 0–20) |
| wing1/2.filt | 1.35 | −8 | 0 | 20 | wing*.tnm (keys 0–20) |
| loading_word.filt | 1.0 | 0 | 0 | 24 | loading_word.tnm (keys 0–25) |
| loading_tweak.filt | 1.0 | 0 | 0 | 10 | loading_word.mnm (tex keys 0–10) |
| load_light.filt | 1.0 | 0 | 0 | 20 | load_light.tnm (keys 0–20) |

Other proven values: `receipt_on.filt` scale 0.05, end 1 (plays
receipt_on.tnm 20× slow); track `gem_bonus*.filt` scale 1.5 end 200,
`gem2.filt` scale 0.8 end 200, `lightning_*.filt` end 24,
`star*.filt` end 100, `side_rails_*.filt` [15,0,0,15] hdr_c=3;
crowd `peak_shake.filt` scale 7 end 30 (target peak_shake.tnm keys
0–30), `glow_plane_*.filt` scale 10 end 300, `meter_fire*.filt`
scales 4–45 ends 80–400 with target "" (owner group);
star `amp_tube_glow_meter.filt` scale 2 end 30.
Anomaly: `peak_effects_on.filt` end bytes are a huge float
(~1×10³⁸) — an "end = ∞" sentinel **[inferred]**; its target is the
group `top_level_peak.grp`, and `peak_effects_off.filt` is the same
filter with end 0.

## 6. Group animation and visibility

A Group's own Anim header (§1) plus its child anims/filters make the
group the usual script handle: `(grp set_frame f)`,
`(grp animate (dest f) (period …) (units …))`.  Children not listed
in any group (empty groups such as `load_blink.view`,
`ss_songlist.view`, `sv_mapadjust.grp`, `printerpaper_scroll.grp`)
are runtime containers — list elements, spawned flashes etc. are
created under them by the engine/UI code.

Visibility is runtime state, not in the anim bodies: scripts use
`set_showing` (e.g. splash.dtb `(splash_legal.view set_showing
TRUE)` on finish_load, hud_panel `set_meters_showing`), and
`UITrigger`/`EventTrigger` objects (endgame `receipt_on.trg`,
crowd_meter has 5 EventTriggers) gate anims on panel events —
their bodies are string-scanned only in `tools/milo_scene.py`
(`parse_generic` + Anim header for Anim-derived types) **[unknown
bodies]**.

## 7. UIList, BandButton, BandLabel/Text controllers

### UIList (rev 2) — partial **[inferred tail]**

```
rev 2, u32, u32, string type_name, u8,
float/colour stream (pre_floats in dumps),
string target_view (container group, e.g. "ss_songlist.view"),
tail u32s/floats (raw in dumps)
```

Editor fields (ui_objects.dtb): `spacing, arrow_offset,
display_num, circular, fade_offset, scroll_time`.
`ss_song.lst` (sel_song.milo, type `"song"`): target_view
`ss_songlist.view`; tail contains the values (unaligned floats)
5.0, 40.0, 30.0 and int 75 among the tail u32s — candidate mapping
spacing/arrow_offset/display_num/scroll_time is **[unknown]**; the
raw tail is preserved (`tail_u32s`, `tail_hex`) in dumps.
The GH2 `"song"` list type (ui_objects.dtb) uses
`list_song.milo` element templates
`(header.txt)(list.txt)(stars.txt)(stars_gold.mesh)(score.txt)
(checkmark.mesh)(blurb.txt)`, vertical, with per-element
normal/focused/disabled/selecting colours (focused highlight
(0,0,1), selecting (1,0,0) for text elements).
Runtime behaviour (proven from career.dtb `sel_song_panel`):
`(ss_song.lst set_provider song_provider)`, focus = list,
joypad `(hold_ms 500) (repeat_ms 80)`, and on scroll
`(sel_song.view set_frame frame)` with
`frame = selected_pos + num_headers(pos)` — i.e. the
ss_songlist.tnm paper scroll (below) is indexed by list position
plus section-header count, one frame per row.
List *elements* (song titles/stars/scores) are spawned at runtime
from `list_song.milo` Text templates (header/list/stars/score/
blurb texts, dyingmarker.font, align 33/36, size 25–26,
list.txt wrap width 320, scale 0.75) — they do not exist in the
static file.

### BandButton focus/select animation

Class defaults (GH2 BandButton in ui_objects.dtb, not per-instance):
`select_frames 10`, `focus_anim_duration 0.1`.
Per-panel PanelDir root-tail properties (packed colours are
little-endian B,G,R,0 bytes after the property name; numbers are
tag-1 floats) **[proven]**:

| file | normal | focus | selecting | disabled | focus_scale | jitter |
|---|---|---|---|---|---|---|
| main.milo | 0x232b72 | 0xd1d1d1 | 0xebebeb | 0x333333 | 1.075 | 0.1 |
| endgame.milo | 0x282828 | 0x0000e5 | 0xe5e5e5 | 0x666666 | 1.2 | 0.1 |
| splash/loading/sel_venue | varies | … | … | 0x666666 | — (absent) | — |

The focus template is `button.milo`: `button.txt` Text
("TEST", impactor.font, align 33, colour 0.9 grey, size 30) +
`button.tnm` (target "", rot identity@0, scale
(1,1,1)@0,(1,1,1)@1,(1.05,1,1.05)@2,(1.1,1,1.1)@3,(1.1,1,1.1)@4) —
a 4-frame ×-scale pulse to 1.1 (cf. main focus_scale 1.075).
BandButton instance tails (49 B, scene-graph doc §9) carry
fit_text u32@0 (1 main / 2 endgame / 0 venue), box w/h, align@16,
and floats @28=0.5, @32 focus-related (1.0 main, 2.0 endgame,
0 venue), @37 −0.05 (main) / 0, @41 28–30, @45 wrap-ish
280 (main) / 400 (venue) / 1000 (endgame) **[inferred]**;
@20 is small ints on labels but garbage-looking on some buttons
(endgame 942/7781) **[unknown]**.  `linked_button_inferred` is the
nav neighbour string: main buttons form the cycle
career→quickspin→multiplayer→tutorial→options→career.

### BandLabel / Text dynamic fields

BandLabel tail (65 B, scene-graph doc §7) mapped against the
UILabel/BandLabel editor fields (fit_text, width, height,
wrap_width, text_size, leading, kerning, alignment, all_caps,
deltaX/Z/Rot, colour):

* Proven values: fit u32@0 (2 = stretched/just-fit in most, 0 in
  mm_msg/endgame_title), w@4, h@8, scale@12, align@16,
  colour@49 RGBA.  Scale is the text-size multiplier
  (legal 0.68, tip 0.9, song_data/headline 0.8, percent 0.7).
* Align **[inferred bitfield]**: vertical bits 16 (top) / 32
  (middle) + horizontal 1 (left) / 2 (centre) / 4 (right).
  33 = middle-left (tip.lbl, list.txt, percent labels),
  34 = middle-centre (splash labels, main/endgame buttons),
  36 = middle-right (score.txt), 18 = top-centre (main template
  texts).  Consistent with every label's layout intent.
* @20 small int (0–21 on labels; leading **[inferred]**),
  @28/@32 f32 (0/0.5 and 0/3.0; delta/jitter **[unknown]**),
  u8@36 (all_caps candidate: 1 on legal/headline labels),
  @37 f32 (0.05 on several endgame labels; 0 elsewhere),
  @41 (24–44) / @45 (320–2000) **[unknown — wrap_width/text_size
  candidates]**.  Text tokens (`splash_anybutton`, `eg_score`,
  `QUICK_PLAY`, …) are localisation keys resolved at runtime;
  literal texts are used as-is.
* Text (rev 17): align@… same bitfield; tail floats
  [colour RGBA, wrap_width (@4: 320 in list.txt, 0 elsewhere),
  scale (@5: 0.75 list.txt, 1.0 else), 0, 0, size (@8: 30 button,
  25–26 list_song, 12 HUD, 1.0 with |Z|=22 in main templates), 0].

## 8. Per-screen animation data and script references

### loading.milo_ps2 (PanelDir)

Script (loading.dtb `loading_panel.enter`):
`animate_forever_30fps flyingtape2.grp` and
`animate_forever_30fps loading_word.grp`
(range 0–18144000, period 604800 s, kTaskUISeconds ⇒ 30 frames/s).
Groups contain the filters; anim keys are 30 fps frames.

* `loading_word.tnm` → loading_word.mesh, hdr_b 7.990723, c=1:
  rot 11 keys — quat ≈ (0.683,−0.183,0.183,0.683) wobbling ±0.015
  every 5 frames (times 0,4.9999,5,9.9999,10,…,25: hold/jump pairs);
  trans 11 keys (−4,0,31)@0/4.9999, (−3,0,30)@5/9.9999,
  (−1,0,31)@10/14.9999, (−3,0,28)@15/19.9999, (−2,0,29)@20/24.9999,
  (−4,0,31)@25; scale (1,1,1)@0. Filter end 24 (loop).
* `loading_word.mnm` → loading_word.mat: tex gw@0, gw2@5, gw@10
  (loading word flashes between two textures every 5 frames ≈6 Hz;
  via loading_tweak.filt scale1 end10 loop).
* `tape.tnm` → flyingtape.grp (hdr_b 10.787477): rot 9 keys —
  identity@0/3, −1.5°@4.13 hold@7, +1°@8.0625 hold@13,
  −0.5°@13.875 hold@19, identity@20; trans 4 keys
  (8,0,92.84)@0 → (8,0,60)@7.125 → (8,0,80)@13.125 → (8,0,92.84)@20
  (cassette bobs down 32.84 units and back). tape.filt scale 1.35
  end 20 ⇒ ≈14.8-frame cycle at 30 fps.
* `wing1/2.tnm` → wing1/2.mesh (hdr_b 2.787477 = tape − 8):
  identity@0/6.99, rotated −54.5° about Y (quat (0,−0.457,0,0.889))
  @7 hold@19.99, identity@20.  Filters scale 1.35, start −8, end 20.
* `load_light.tnm` (target ""): rot identity@0/5, 180°@5/10,
  identity@10/15, 180°@15/20, identity@20; trans single
  (42.026,0,127.806)@0; scale (3,3,3)@0/10, (0,0,0)@10/20,
  (3,3,3)@20 — a blinking/scaling light flash (owner unresolved).
* `load_blink.view` is the empty group in loading_word.grp's
  sibling `loading.view`; `ready.mesh` is the "get ready" flash quad
  under loading.grp.  Renders: `/tmp/milo_anim_renders/loading_f*.png`
  (wings flat at f0, raised at f7/f14).

### splash.milo_ps2 (PanelDir) — no keyframed anims in file

splash.milo contains **zero** TransAnim/MatAnim/AnimFilter objects
(5 Tex, 5 Mat, 5 Mesh, 2 Group, 2 BandLabel).  splash.dtb
`splash_panel`: finish_load `(splash.view set_frame 0)`,
`(splash_legal.view set_showing TRUE)`; enter
`(splash.view animate (period 3.333) (range 0 100))`, then attract
mode after `DELAY_BEFORE_ATTRACT_SEC`.  The 3.333 s / 0–100 group
animation therefore drives no keys in this file (PanelDir's own
`start`/`ui_enter` anims come from the root tail / metacam.milo
panel machinery) — the poster itself is static **[proven from TOC +
script]**.  Render: `/tmp/milo_anim_renders/splash_f0.png`.

### sel_venue.milo_ps2 (PanelDir) — venue carousel

Script (career.dtb `sel_venue_panel`): on enter
`venue_anims.grp set_frame (index+1)` (venue index 0–7);
on focus `(venue_anims.grp animate (dest frame)
(period VENUE_MAP_SCROLL_SEC=0.3) (units kTaskUISeconds))`.
Group frame 0–8 is venue-index space (frame = index+1).

* `sv_map.tnm` → sv_map.view (hdr_b 8.25, c=1): 16 rot + 16 trans
  keys.  Trans holds then slides: (0,25,45)@0/1.2 → (0,0,−400)@1.75/
  2.2 → (0,0,−820)@2.8/3.2 → (0,0,−1270)@3.8/4.2 →
  (0,−30,−1700)@4.8/5.2 → (0,−70,−2140)@5.8/6.2 →
  (0,−120,−2570)@6.8/7.2 → (0,−260,−3000)@7.8/8.0.
  Rot x-quat eases 2°@0 → 1°@1.8 → 0@2.8 → −0.5°@4.8 → −1°@5.8 →
  −1.5°@6.8 → −3°@7.8 (map tilts as it scrolls).  Rest local
  (0,−260,−3000) = frame-8 key.
* Banner TransAnims (c=0 range) centre their view group at exactly
  one frame and offset it otherwise (rest local = offset key):

  | frame | venue | banner keys (offset → (0,0,0) → offset) |
  |---|---|---|
  | 1 | battle | (−110,0,−30)@0 → 0@1 → offset@2 |
  | 2 | small club 1 | (75,0,25)@1 → 0@2 → offset@3 |
  | 3 | small club 2 | (−100,0,50)@2 → 0@3 → offset@4 |
  | 4 | big club | (120,0,−30)@3 → 0@4 → offset@5 |
  | 5 | theatre | (−80,0,−20)@4 → 0@5 → offset@6 |
  | 6 | fest | (100,0,−40)@5 → 0@6 → offset@7 |
  | 7 | arena | (−105,0,−40)@6 → 0@7 → offset@8 |
  | 8 | stone | (75,0,0)@7 → 0@8 |

* `highlight_*.mnm` → sv_venue_*.mat (c=2 shuttle): colour pulse
  dim (0.27,0.35,0.47,1) → white (1,1,1,1) → dim at
  centre−0.25 / centre / centre+0.25 (battle 0.75/1/1.25,
  arena 6.75/7/7.25, …) — the focused venue flashes white.
* `venue_anims.grp` (hdr_b 8.25, c=0) lists all 9 TransAnims + 8
  MatAnims as children; `sv_mapadjust.grp` is empty (runtime).
  Buttons are BandButtons (hand font, box 400×40 except battle
  141.2 wide, texts basement/small_club/big_club/arena/theatre/
  Toxic Summer Tour) repositioned by the map/banner anims — their
  saved transforms cluster near the origin.
* Renders are ortho auto-bounds strips (`venue_f1/f4/f7.png`):
  the map is a 3-D strip along −Z/Y and needs the external venue
  camera (metacam.milo, not in this file) for the in-game framing.

### sel_song.milo_ps2 / sel_song_quickplay.milo_ps2

* `ss_songlist.tnm` → ss_setlist.view: rot 0 keys, trans
  (0,0,0)@0 → (0,0,2800)@70, scale none, hdr_b 0, c=1.
  Script (career.dtb): `(sel_song.view set_frame frame)` with
  `frame = selected_pos + num_headers(pos)` on every scroll —
  40 world units of paper per list row, max frame 70.
  Quickplay adds doodle meshes on the same long paper
  (scene-graph findings).
* `ss_song.lst` UIList type "song" (§7): runtime elements from
  list_song.milo templates; panel focus is the list, joypad
  hold 500 ms / repeat 80 ms.
* Render: `selsong_f0/f35/f70.png` (paper scrolls up; no song
  titles until the UIList spawns elements at runtime).

### main.milo_ps2 (PanelDir)

No TransAnim targets the buttons in main.milo directly (one
anim named `"1"`, target "", 1 rot key + trivial scale — a
template stub).  Button focus behaviour comes from §7:
focus_scale 1.075, jitter interval 0.1 s, button.tnm pulse
template from button.milo, select over 10 frames / 0.1 s focus
anim.  Root tail anim names: `start` ×3 (+ `ui_enter` in
splash/loading tails).

### endgame.milo_ps2 — receipt scroll

* `receipt_on.tnm` (hdr_b 1.0, c=2 shuttle, target ""):
  trans (0,0,−600)@0 → (0,0,0)@1; `receipt_on.filt` scale 0.05
  end 1 ⇒ the receipt slides in over ≈20 s of group time
  **[inferred]**; `receipt_on.trg` (UITrigger) gates it.
  Root tail references `receipt_on.tnm` directly.
* `receipt_scroll.tnm` → printerpaper_scroll.grp (c=0):
  rot (0,0.0087,0,0.9997)@1 → (0,−0.0174,0,0.9997)@2;
  trans (0,0,−100)@1 → (−20,0,640)@2 (rest local = first key).
  Script (endgame.dtb): on up/down button
  `(receipt_scroll.tnm animate (dest (* 2 num_data) | 0)
  (units kTaskUISeconds))`, stop on button-up — i.e. holding
  scrolls the stats receipt 640 units per 2 frames of dest
  travel **[inferred from keys + script]**; the group is empty in
  endgame.milo (stats rows are runtime/UIList content, cf.
  endgame_stats.milo `stats_sections.lst`).

### HUD (hud.milo_ps2, crowd/star/score/streak displays)

Script (hud_panel.dtb + game.dtb): `intro_start_msg` sets
`meters_slide_in.view` frame 0 and hides meters; `intro_skip`
sets frame `METER_END_FRAME=480`; `slide_meter_in` (called 1.8 s
into the track extend sequence, intro_end at 2.0 s) does
`(meters_slide_in.view animate (period 0.5) (units kTaskSeconds))`
— timeline 0–480 maps to 0.5 s.

* Slide-ins (all hdr_b 480, c=1): score/meter/star slide_in anims
  share the pattern trans from off-screen (score −340, meter +360
  x) easing to rest (−236.77 / +235) with overshoot keys at
  220/260/300/360, rot settling (score z-quat 0.766@0 →
  0.341@480), scale single key (0.65 score / 0.6 meter).
  `star_slide_in1/2.tnm` have target "" (owner star-meter group).
* Shakes: `score_shake.tnm` (rot jitter keys 0–8, trans single
  rest key@25), `meter_shake.tnm` (8 rot keys 0–25).  Played by
  C++ on big streaks/hits, not by script.
* Message bounce (`hud1_message0.tnm` etc., hdr_b ≈16, c=1,
  target the message Text): rot 20 keys (±1.5° wobble y, 0–40),
  trans 14 keys (hold/jump pairs, final exit
  (−2.5,−50,50)@39 → (−2.5,−50,275)@48 — slides up off-screen),
  scale pop (0.001@0 → 2@6 → 1.5@8, then clamped 1.5 = rest |X|).
  Internal name_str is hud1_message0.tnm even on hud2/hud3 copies.
* `score_colors.mnm` → score_digit.mat: colour cycle times 0–4
  ending (0,0.75,1,1)@4 (the digit tint).  `multi_hud_arrow*.tnm`
  rotate the multi arrow (keys 0–100 / 0–10), `multi_hud_logo.mnm`
  / `multi_hud_middle_glow.mnm` pulse colour/alpha.
* crowd_meter.milo (BandCrowdMeterDir): `rock_needle.tnm` →
  hud1_rock_needle.view, rot-only quat about Y:
  (0,−0.326,0,0.946)@0 (≈−38°) → (0,−0.126,0,0.992)@33 (≈−14.5°) →
  (0,0.141,0,0.990)@66 (≈+16°) → (0,0.309,0,0.951)@100 (≈+36°),
  hdr_b 100.  The same 0–100 frame drives the traffic-light
  MatAnims: red bright (0.9,0,0)@0–33 then dim (0.65,0,0)@33,
  yellow (0.35)@0–33 → (0.65)@33–66, green (0.65)@0–66 →
  (0.9)@66–100 — i.e. C++ sets frame = excitement·100 and needle +
  lights agree **[inferred from key alignment]**.
  `peak_shake.tnm` trans jitter ±2 (0–30, target "") via
  peak_shake.filt scale 7; `flame_color.mnm` colour keys
  0–40; `glow_plane_blue/yellow.mnm` colour keys 0–300 with
  matching filters scale 10 end 300; `meter_fire*.filt`
  scale 4–100 ends 80–400 drive the (undecoded) ParticleSys fire.
  Renders: `crowd_f0/f33/f66/f100.png` (needle sweeps left→right;
  note all state MatAnims are applied simultaneously by the
  reference renderer — in game C++ selects states via filters).
* star_meter.milo (BandStarMeterDir): lightning MatAnims swap
  textures on the same pattern as §4 ch6 (filt ends 18–26 per
  quad, scale 1; amp_tube_glow.filt scale 1 end 15,
  amp_tube_glow_meter.filt scale 2 end 30);
  `amp_tube_glow.mnm` alpha 1@0 → 0.5@15;
  `amp_inside_bar_path.tnm` targets a ParticleSys (.part, no
  transform in the static scene — skipped with warning).
* score_display.milo / streak_display.milo: **no** TransAnim/
  MatAnim for digits/pips in the standalone files (streak has the
  slide/shake copies + score_colors).  Digit/pip lit states are
  C++ material swaps on `score_digit.mat`/`score_*.mat` at runtime
  (static rest shows "  3768" / "x4").

### track.milo_ps2 (PanelDir) — highway effects

TrackPanel script (track_panel.dtb): root frame 0–`TRACK_END_FRAME`
1920 is the extend timeline; `animate_track_out` plays 0→1920 in
1 s (kTaskSeconds), tutorial variants 0.6 s (kTaskTutorialSeconds);
`do_extend_sequence` pops smashers 0–3 at 1.3/1.4/1.5/1.6 s and
−1 at 2.0 s with nowbar sfx.  Player star-power (player.dtb):
`(extend_anim animate (range 2000 2025) (period 0.8))`, beat-cheat
variant period 0.4 (game.dtb).

* `extend_track_normal.tnm` → track.cam: trans
  (0.197,64,17.942)@0 → (0.197,−63.218,17.942)@1440 (cam pulls
  from behind/above the track start to rest over the 1920-frame
  extend); rot 9 keys: rest quat (−0.0523,0,0,0.9986)@0 and @2000,
  shake wobble @2002–2025 (the star-power deploy kick, played by
  the range-2000–2025 script call).  `track_shake_2x/3x/4x.tnm`
  are the same shake at 25-frame loops (hdr_b 10.81/12.00/21.61).
* Gem/smasher: `gem_smasher.tnm` → gem_smasher.mesh trans
  z 0.0014@0 → 0.71@1 → 0.0014@5 → 0.0014@100 (pop up 0.71 then
  settle; sentinel key at 100 = loop end); `gem_smasher_hit.tnm`
  same with peak 0.35.  Smasher mats are C++-swapped
  (`gem_smasher`, `gem_smasher_%s` pressed, `now_ring_%s` ring —
  track_graphics.dtb).  `gem_sparkle.tnm`: rot tumble 0–60 +
  scale pulse 0.09→2.0 (keys @0,5,10,17,24,30,33,37,60).
  `star_base.tnm`/`star.tnm`: spin 0→360° about Z over 0–100
  (quat (0,0,0,−1)@0 → (0,0,−0.707,−0.707)@25 → (0,0,−1,0)@50 →
  (0,0,1)@100), filt end 100.
* Explode/splinter: `track_explodeNN.tnm` (20 anims) 101 rot +
  101 trans keys at times 0–100 (debris trajectories, e.g.
  explode01 trans (0,0.012,0)@0 → (−9.6,−11.7,2.1)@11 → …);
  `track_splinterNN.tnm` 4–6 keys over 0–100.  Played by C++
  when the track breaks (filt `track_explode.filt` targets the
  `track_explode.view` group, scale 2.5 end 400).
* Smash combo lightning: `smash_combo_lightning01–03.tnm` rot
  wobble 0–10 + matching `.mnm` colour anims (filts scale 2
  end 10).  `smash_flamelight_*.tnm` (target meshes, name_str
  copied from normal variant) + `.mnm` colour.
* Surface/rails/gems MatAnims: `track_surface.mnm` tex-offset
  (0,0)→(0,−1)@100 (filt end 100); `side_rails_*.mnm` colour
  (warning (0.2,0.2,0)@15 etc.) via filts [15,0,0,15] hdr_c=3;
  `gem_bonus*.mnm` tex-rotation −π/2 per 25 (§4);
  `gem_2.mnm` rotation keys above; `lightning_1/2.mnm` tex swap
  lightningB_01–08 @0,3,…,21 (filts end 24);
  `freestyle.mnm`, `burn_castlight.mnm` colour + `burn_castlight.tnm`
  scale flicker (0.8@0, 1@1, 0.6@4, 1.2@7, 0.8@10).
  ParticleSys/ParticleSysAnim bodies (20+18 objects) are decoded
  in §12 (the port's live pools consume them via
  `tools/build_trackfx.py` → `port/src/trackfx_meta.blood`).

## 9. Reference renderer (`tools/milo_anim.py`)

```
python3 tools/milo_anim.py FILE --list-anims
python3 tools/milo_anim.py FILE --dump out.json
python3 tools/milo_anim.py FILE --eval-target loading_word.mesh --frame 12
python3 tools/milo_anim.py FILE --render-out /tmp/milo_anim_renders/loading --frames 0,7,14,25
python3 tools/milo_anim.py FILE --render-out /tmp/out --frames 1,4,7 --bounds auto   # venue
python3 tools/milo_anim.py hud.milo_ps2 --render-out /tmp/out --frames 0,480 --anims score_slide_in.tnm,meter_slide_in.tnm
```

* Evaluation is in anim-frame units; AnimFilter mapping is applied
  unless `--no-filt`.  `--anims` restricts which anims are applied.
* Hierarchy worlds are recomputed only for animated subtrees
  (untouched objects keep saved worlds — required for track.milo).
* Known limitations: all-name anims applied simultaneously unless
  `--anims` is given (mutually exclusive state anims — crowd lights,
  slide vs shake — will blend); ""-target and .part-target anims
  skipped; tex-rotation not rendered; UIList elements, digit/pip
  states, particles and BandButton focus text are runtime/spawned;
  venue/hud composite framing needs the external cameras documented
  in the scene-graph findings.
* Reference renders (not committed) are in `/tmp/milo_anim_renders/`:
  `loading_f0/7/14/25.png`, `venue_f1/4/7.png`, `crowd_f0/33/66/100.png`,
  `hudslide2_f0/260/480.png`, `selsong_f0/35/70.png`,
  `splash_f0.png`, `star_f0/18.png`, `track2_f0/720/1440/2025.png`.

## 10. What remains unresolved

1. Anim header `hdr_b` (period vs saved frame, §1) and `hdr_c`
   (ANIM_ENUM vs RATE_ENUM; side-rails filter value 3), the file
   location of `rate`, and the TransAnim trailer flag/tail bytes.
   Tracing the engine Anim load/save in `decomp/full3/decompiled.c`
   (save side uses the FUN_002c8ac8 write helpers; no string table
   survives to name the class) is the way to settle these.
2. MatAnim ch3/ch4/ch5 exact property names (tex offset/scale/
   rotation are inferred from values), the ch1 alpha garbage
   patterns, and ch2 alpha-vs-colour interaction.
3. UIList tail field order (spacing/arrow_offset/display_num/
   circular/fade_offset/scroll_time) and the pre-floats colour
   stream layout; BandLabel/BandButton tail @20/@28/@32/@41/@45.
4. MeshAnim, EnvAnim, LightAnim/CamAnim bodies (ParticleSys and
   ParticleSysAnim are decoded, see §12);
   UITrigger/EventTrigger bodies; `track_explode.filt`-style group
   filters and `peak_effects_on.filt`'s extreme end value.
   ParticleSys bodies (emitter parent/material/position are
   decoded and packed; emission parameters are not, §11/mesh_art
   v2). CamShot per-frame separators and the tail sentinel are
   partially identified (§11).
5. ""-target ownership (button/load_light/star_slide_in/
   peak_shake) and gem_glow.mnm's empty MatAnim target.
6. Mesh/particle/material rendering gaps inherited from the static
   renderer (blend modes, strip remainder, perspective-correct
   interpolation, font glyph metrics) — see
   `docs/milo_scene_findings.md` "What remains unknown".

## 11. CamShot (venue camera shots) — property stream and frames decoded

`world/<venue>/gen/<venue>.milo_ps2` (and the `_coop`/`_mp`
variants) contain only CamShot objects (rev 20; 27-46 per venue,
293 base shots / 441 including variants across the eight venues)
— the director's shot library. `tools/milo_scene.py
parse_camshot` now decodes the whole segment **[proven:
parses all 441 CamShots exactly through the property stream +
frame-list header; frame_count equals the embedded-pose count
in every shot]**:

* **Header**: Object base (u32 0, family string always `"band"`
  in samples, u8 bool 1).
* **Property stream**: u32 node count N, u16 pad (0 in all
  samples), then N BinStream DataNodes (tag encoding as in
  `tools/dtb.py`: 0 = i32, 1 = f32, 5 = symbol string, 4 =
  object-name string, 0x10 = array of u16 count + u32 pad +
  child nodes). The nodes form key/value pairs — the director
  gating properties, named after the CamShot editor fields in
  `world/gen/world_objects.dtb` (`CamShot` type `band`):
  `distance` symbol (null/near/far/closeup/behind), `facing`
  symbol (null/left/right), `special` bool, `solo` symbol
  (ok/only/never), `hide_crowd` bool, `force_char_lod` int,
  `walk_ok` / `starpower_ok` / `far_starpower_ok` / `jump_ok` /
  `low_excitement_ok` / `crowd_face_camera` bools,
  `bad_waypoints` array of waypoint object strings
  (`*.way`), and one `next_shot` object string in the corpus.
  N is even in every sample (key,value pairs).
* **Frame-list header** (16 bytes): u32 4 (constant in all
  441), f32 b (0 in 242 shots, up to ~10379; semantics
  **[unknown]** — a saved counter/duration candidate), u32 c
  in {0,1} (**[unknown]** bool), u32 `frame_count`.
* **Frames** (1-5 per shot): frame 0 is inline; later frames
  usually carry a 13-byte rev20 empty-object header plus up to
  8 pre-floats, but some (solo) variants omit the header, so
  frames are extracted pose-anchored on the validated
  12-float pose matrices (columns X,Y,Z,T; eye = T, forward =
  Y, up = Z — the Cam-node convention; evidence unchanged
  from the pose-only decode: balcony pairs are near-identical
  far-audience poses, Intro pairs dolly, band_POV looks back
  at the crowd):
  * pre-floats immediately before the pose — frame 0 carries
    4, later frames up to 8. The **last pre-float is the frame
    FOV in radians [inferred]**: observed 0.21..1.22, or
    exactly 0 (engine default) on some frames; recurring
    authored values include pi/3 (1.0472), 0.6024 (the UI cam
    fov), 0.3491 (20 deg). Earlier pre-floats are pairs of
    small values (0.2/0.2/1.0/0.8-like, tilt/roll or focus
    offset candidates) and larger values (0..300, near/far or
    dolly candidates) — not individually identified.
  * 5 post-floats `[target_a, target_b, ~0.5, interp_duration,
    ~0.9]`: the first pair is nonzero mainly on floor shots
    (target offset/roll candidates, e.g. -0.44/0.11);
    `interp_duration` **[inferred seconds]** (0.03..6,
    grouping at 0.4/0.6/1.0/1.2/2.0) is the shot->shot or
    frame->frame blend time.
  * focus strings after the post-floats until the next pose:
    character + focus mesh/bone pairs (possibly empty), e.g.
    `guitarist0` / `bone_spine1.mesh`,
    `spot_neck_fret20.mesh`; some frames carry two pairs.
* **Tail** after the last frame: a rev20 sentinel block (nine
  floats; slots 5..8 are usually 10 / 10000 / 0.9 / -1), the
  **category string** (first non-focus string after the last
  pose — `INTRO`, `flr_near_rt`, `balcony_lft`, `WIN`, ...
  **[inferred, plausible on all 441]**), then remaining tail
  words and actor strings (`crowd`, `singer`, ...), preserved
  raw. Per-frame separators between the focus block and the
  next frame header are only partially identified (header
  present in most shots, absent in solo variants), which is
  why extraction is pose-anchored rather than sequential.

Port use: `tools/build_venue_shots.py` packs the wide gameplay
shots (special=0, distance=far, solo!=only; 106 shots) into
`port/src/venue_shots_meta.blood`, and `gh.scene_render`'s
CamShot director (`venue_director_*`) cycles them every 10 s
of anim time with quantised interpolation between each shot's
first/last poses (4 cache steps per shot, so the static
backdrop cache re-renders only on a step change), gating on
the decoded properties (`starpower_ok` under SHOT_MODE_SP,
`low_excitement_ok` when calm). The tuned static
`venue_camera` poses remain the fallback when no shot is
eligible (e.g. out-of-range venue); they were calibrated
between the same balcony/flr_far shot eyes the director now
cycles through.
Port use (`gh.scene_render.venue_camera`): the fixed gameplay
backdrop camera is centred between the `balcony_*` (far) and
`flr_far_*` (floor) shot eyes — e.g. small1 balcony eyes at
(milo) (95,−573,66)/(−218,−366,80) and flr_far at (91,−390,69)
bracket the port eye (0,−385,72); stone balcony eyes at
(159,−1610,−303)/(−190,−769,−164) and flr_far at (370,−574,−273)
bracket the port eye (0,−1020,−210) targeting the stone circle.
Shot FOV is not identified in the stream (port uses tuned
0.70-0.85 rad), and the director's shot-selection logic
(distance/facing/special gating above) is not evaluated: the
backdrop camera is static per venue, with the animated content
layered over the cache instead (see `docs/mesh_art_format.md`).

## 12. ParticleSys (rev 27) and ParticleSysAnim (rev 3) — decoded

Parsers: `parse_particlesys` / `parse_particlesysanim` in
`tools/milo_scene.py` (wired into `parse_scene`). Validation:
**all 216 ParticleSys and all 97 ParticleSysAnim segments on disc
parse exactly to segment end** with the layouts below (the only
warnings are pre-existing transform-tail notes on emit-mesh
systems, whose tail floats hold small ints). Port consumption:
`tools/build_trackfx.py` → `port/src/trackfx_meta.blood`, evaluated
by `gh.hudart.track_particle` / `sys_pair` / `sys_colour` and drawn
in `gh.game.draw_gameplay_particles` / `draw_lose_explode`.

### ParticleSys body **[proven layout]**

```
rev 27, Object base, Anim header (superclasses Anim+Draw+Trans),
Trans transform block (109B, §1/§2 conventions)
string  parent        owning group/view ("" for tail_bonus.part)
u32     subrev        3 in all 216 samples
u8      flag_a        0/1 (210x1, 6x0 on disc)
41 x f32 emitter fields (below)
string  bounce        optional *.trans bounce object ("" = none)
3 x f32 gravity       drift/accel vec3 [inferred]
string  mat           particle material (flare_up, fuse_burn, ...)
u32     c_flag_a
11 x f32              vec3 + colourA RGBA + colourB RGBA [inferred]
u32     c_int         pool-size-like int [inferred]
4 x f32               two authored pairs [unknown]
u8      c_flag_b
f32     c_last
string  name_str      usually the TOC name
string  emit_mesh     sampled-mesh emitter ("" or a *.mesh name)
u8      has_points    if 1: u32 count + count x 8xf32 sampled
                      points (pos xyz, colour RGBA, value);
                      only web_lights_glows.part (169 points)
```

The 41 emitter floats, in file order (checked against the ParticleSysAnim keys and
PS2 footage of the track effects). Times are in frames at 30 fps:

| floats | field |
|---|---|
| [0..4] | reserved |
| [5,6] | life pair (frames) |
| [7..12] | emit box corners |
| [13,14] | speed pair (units per frame) |
| [15,16] [17,18] | pitch and yaw pairs (radians) |
| [19,20] | emit rate pair (per frame) |
| [21,22] | start size pair |
| [23,24] | growth pair |
| [25..40] | start colour low/high, end colour low/high (RGBA) |

The vec3 after `bounce` is a force per frame squared, the second of the 11 floats is the
shrink ratio and `c_int` is the most particles alive at once. ParticleSysAnim channels:
0 start colour, 1 end colour, 2 emit rate, 3 speed, 4 life, 5 start size; its `name_str`
names the object that owns the keys.

Track systems (20): `smash_normal_0..3` (flare_up/flare_up1/
fuse_burn/smash_ignition mats), `smash_star_0..3`,
`smash_bonus_1..4` (incl. `starfire_3.mat` on bonus_4),
`smash_combo_burst`, `burn_tail_base`/`burn_tail_big`,
`tail_bonus` (whammyparticle tex), `finishline`, and
`track_explode_01/_2/_3` (sawdust1/sawdust2/smoke mats).
Mat→texture: flare_up→flame_part, flare_up1→flame_part2,
fuse_burn→startime, fuse_burn_new→fuse, fuse_burn_big→fuse_big,
smash_ignition→spark2, starfire_3→starfire_one,
explode_sawdust1/2→sawdust01/02, explode_smoke→trackexplodesmoke.

### ParticleSysAnim body **[proven layout]**

```
rev 3, Object base, Anim header, string target (*.part)
ch0: u32 n, n x (RGBA + time)      -> colour stop0
ch1: u32 n, n x (RGBA + time)      -> colour stop2
ch2: u32 n, n x (pair + time)      -> velocity pair
string name_str
ch3: u32 n, n x (pair + time)      -> life pair
ch4: u32 n, n x (pair + time)      -> count pair
ch5: u32 n, n x (pair + time)      -> size pair
```
Key times are anim-frame units (30fps group frame). Channel→field
mapping is inferred but cross-validated: in `burn_tail_base/
burn_tail_big.panim` and `smash_combo_burst.panim` the first key of
ch0/ch1/ch3/ch4/ch5 exactly equals the targeted system's static
fields (@25, @33, @13, @5, @21 respectively). Smash panims animate
only ch2 (velocity spikes: flare (3,4)@frame2, ignition (10,20)@0,
combo (50,50)@1, explode_01 (80,80)@16); burn panims animate
colours + life/size over frames 0/10/20.

### Port evaluation (goal-trackfx)

`gh.hudart.track_particle(sys, seed, age_ms, spawn_frame)` is a
pure function: life/velocity/size pairs from `sys_pair` (panim at
spawn frame, else static), direction from the angle pairs + emit
box + gravity (milo units × 30px/unit at the receptor), colour
from the 4 stops with panim stop0/stop2 overrides, size capped at
240px and counts capped by the caller for the frame budget.
Spawns stagger over the panim ch2 span. Hit uses the
normal/star/bonus quadruples by grade/SP state, miss uses the
explode-smoke + ignition pools, overstrum the ignition pool,
whammy/sustain the burn_tail pools, and the lose screen plays the
20 `track_explodeNN.tnm` + 5 splinter trajectories (sampled to a
5-frame grid in trackfx_meta) on the baked debris meshes under
`track_explode.filt` (scale 2.5) with the authored
`track_explode.cam`, plus the three explode particle pools.
Still inferred/limited: exact emitter update order and units
(the port clamps life to [80ms,4000ms] and caps billboards),
spin is recorded but not rendered (axis-aligned blitter), and the
`c_*` tail block's pair semantics beyond c_int-as-pool-cap.
