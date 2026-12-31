# `.milo_ps2` scene-graph bodies (non-texture objects)

Decoded for the GH2 PS2 UI/HUD/track files (`expanded/ui/gen`,
`expanded/hud/gen`, `expanded/track/gen`) and cross-checked against the
engine decompilation (`decomp/full3/decompiled.c`, e.g. Mat load/save
`FUN_001ce8b8`/`FUN_001ce158`, RndMat `FUN_003d5650`/`FUN_001ddfe0`,
Root Dir load/save `FUN_002beb70`+`FUN_002bef18`/`FUN_002bd970`).
The outer container, root TOC and Tex records were already decoded in
`docs/milo_ps2_format.md`; this document covers the object bodies that
follow the TOC.  Parser/renderer: `tools/milo_scene.py`.

Statements are **[proven]** when verified against all 170 UI/HUD/track
files (and, for the core ones, against all 522 disc files) and/or the
binary, **[inferred]** when they rest on the binary/code arithmetic or
on consistent values across files, and **[unknown]** otherwise.

## 0. Stream layout

After decompression the inner stream is `[root segment][object segment]...`,
each terminated by `AD DE AD DE`.  **Segment order == TOC order**
**[proven: 520/522 files match exactly; the two exceptions,
`ui/gen/multi_compete_fo.milo_ps2` and `char/classic/og/gen/classic.milo_ps2`,
contain false `DEADDEAD` patterns inside Tex pixel data]**.  The parser
therefore walks segments sequentially in TOC order and computes Tex
segment lengths from their headers (as in `tools/milo_ps2_decomp.py`), so
false terminators inside Tex pixels cannot desync it.  A Tex record with an
empty filename string (e.g. `winner_photo0.tex` in `endgame.milo_ps2`,
128x128 4bpp) is missed by the stock texture scan; `milo_scene.py` has a
manual fallback parser for that case **[proven]**.

Every segment starts with a `u32` class revision.  Revision by TOC type
**[proven over all 522 files]** (only UI-relevant rows shown):

| rev | TOC types |
|---|---|
| 24 | the root Dir itself (`PanelDir`, `RndDir`, `BandScoreDisplay`, …) |
| 10 | `Tex`, `BandButton` |
| 27 | `Mat` (also `ParticleSys`) |
| 28 | `Mesh` |
| 12 | `Group`, `Cam`, `BandLabel` (all `RndTransformable`-based) |
| 17 | `Text` |
| 6 | `TransAnim`, `Light` |
| 7 | `MatAnim` |
| 1 | `AnimFilter` |

### Common Object base — 13 bytes including the revision **[proven]**

```
+0  u32 revision
+4  u32 0
+8  string            (u32 length + bytes; empty in all UI samples)
+12 u8  bool          (0 in all UI samples; 1 would be followed by an
                       optional subobject -- see FUN_002b1058/FUN_002b0fd8)
```

Strings everywhere are `u32 length + bytes`, no NUL, no padding
(`FUN_002c8400` save / `FUN_002c84d0` load).

## 1. Transform block — 109 bytes **[proven, 1153 Mesh/Cam in ui+hud]**

Starts with `u32 rev = 9`, then 24 `f32`, then 2 `f32`, then `u8`.
The 24 floats are **two 4x3 affine matrices**, each stored as four
Vec3 columns: `X axis, Y axis, Z axis, translation`:

```
world = X*x + Y*y + Z*z + T        (column vectors)
```

* floats 0..11 — **local** transform (relative to the parent Group)
* floats 12..23 — **world** transform, cached at save time
  (identical to local when the parent chain is identity)
* floats 24..25 and the trailing `u8` are zero in every UI/HUD sample;
  a few track meshes have `u32 2` in float slot 24 (recorded, semantics
  **[unknown]**).

Coordinates are Harmonix PS2 space: **X right, Y forward (away from the
UI camera), Z up**.  A first-person/track camera therefore sits at
negative Y looking along +Y.  The standard UI camera (`meta.cam` in
`ui/gen/metacam.milo_ps2`, `ui.cam` in `hud.milo_ps2`) is at
`(0,-768,0)` with identity axes, near 400 / far 1000 / fov 0.602 rad,
which frames 633x475 world units at the Y=0 plane — i.e. the familiar
640x480 UI space (the colour-bars quad in `bars.milo_ps2` is exactly
640x480 world units at Y=0).

Where an object's world matrix is all-zero (duplicate HUD messages such
as `hud3_message0.txt`), the local matrix is the usable one
**[proven in hud.milo_ps2]**.

## 2. Mesh (rev 28, `PsMesh`) **[proven layout; some field names inferred]**

```
+0   rev 28, Object base (13 bytes)
+13  Transform block (109 bytes, ends at +122)
+122 string          parent-group name as saved on the mesh
                     (may be empty even when a Group lists the mesh as a
                     child -- Group child lists are authoritative)
+..  ~25-byte block  u32 rev=3, u8, 4 floats (3rd/4th look like a
                     radius/hash -- [unknown]), u32 0.
                     24 or 25 bytes in samples; parser locates the
                     following material string instead of assuming.
+..  string          material (TOC Mat) name, e.g. "splash_poster.mat";
                     may be empty (e.g. amp_tube_glow.mesh)
+..  string          rep name: usually the mesh's own TOC name, but for
                     shared-geometry instances it names another mesh in
                     the same file (see below)
+..  u32 flags_a     0 in almost all UI meshes; 31/63 in two samples
                     (amp_tube_glow.mesh, track tail02.mesh) -- the
                     following vertex layout is unchanged [proven]
+..  u32 flags_b     1 in all samples
+..  u8  flag_c      0
+..  u32 vertex_count
+..  vertices        vertex_count x 12 f32 (48 bytes):
                       pos3, normal3, color RGBA (4), uv2
+..  u32 face_count
+..  indices         face_count x 3 x u16
+..  remainder       strip/aux section, not fully decoded:
                     for simple quads it is 21 + 2*vertex_count bytes
                     (u32 1, u32 2, u8, u32, u32, u32, u16 indices in
                     reverse order -- [inferred]); the renderer does not
                     need it because the main index buffer precedes it.
```

**Shared geometry (rep instances) [proven]:** many meshes have
`vertex_count = face_count = 0` and a `rep_name` pointing at another mesh
in the same file which holds the real geometry (e.g. all `setlist*.mesh`
pages use `setlist1.mesh`; `mm_flyers*`/`mm_stickers2` use
`mm_stickers1.mesh`; venue banners/maps likewise).  Rendering such a mesh
means: rep geometry + this mesh's own world transform and material.

Local vertex planes vary: poster/score quads lie in the local XZ plane
(Y=0, normal -Y), wall/light/bars quads in the local XY plane (Z=0,
normal +Z); the mesh local transform rotates them into the world XZ
(screen) plane.  Using the cached **world** matrix therefore needs no
hierarchy walk for a static render.

## 3. Group (rev 12, `RndGroup`/`*.view`/`*.grp`) **[proven]**

```
+0   rev 12, Object base
+13  u32 4
+17  u32/f32   (0 in most samples; a float-looking value in some)
+21  u32 0/1
+25  Transform block (109 bytes, ends at +134)
+134 string    parent string (may be empty)
+..  ~25-byte block (rev 3, u8, floats, u32 -- as for Mesh)
+..  u32 child_count
+..  child_count x string   child TOC names, in draw order
+..  string     env name (e.g. "hud.env"; empty in most UI samples)
+..  8 bytes   zeros in samples
```

One anomaly: `hud.view` in `hud.milo_ps2` has extra property bytes in
the block area (contains the string `loop TRUE`); the parser falls back
to locating the child list by structure and warns **[proven anomaly]**.

## 4. Cam (rev 12) **[proven layout]**

Object base, Transform block at +13, parent string at +122, then a
40-byte tail (10 slots), e.g.:

| slot | UI cams (`meta.cam`, `ui.cam`, `splash.cam`) | `track.cam` |
|---|---|---|
| 0 f32 | 400 (near, inferred) | 50 |
| 1 f32 | 1000 (far, inferred) | 250 |
| 2 f32 | 0.602416 (fov rad, ~34.5°, inferred) | 0.410139 |
| 3,4 | 0, 0 | 0, 0 |
| 5,6 | 1, 1 | 1, 1 |
| 7 | 0 | 0 |
| 8 f32 | 0.02 | 0.5 |
| 9 | 0 `[unknown]` | 0 |

Field names in slots 0-2 are **[inferred]** from values/frustum maths;
positions and values are **[proven]**.

## 5. Mat (rev 27, `PsMat`) — fixed header + texture string + 48-byte tail

For UI mats the layout is rigid **[proven: total length is always
149 + tex_name_length]**:

```
+0   rev 27, Object base
+13  u32 subrev-like value (3 for most UI mats; 0..5 across the disc)
+17  19 slots (u32/floats), recorded verbatim in JSON:
       floats 0..3   "color_a"  RGBA -- semantics [inferred]:
                     white (1,1,1,1) for most textured UI mats; grey
                     (0.5,0.5,0.5,1) for button.mat; (0,0.75,1,1) for
                     score-digit mats; (0,0,0.039,0.8) for light.mat.
                     The renderer multiplies texture RGBA by
                     color_a x vertex colour, except that all-black
                     mask textures take color_a as the foreground
                     colour (score digits render as light-blue
                     glyphs this way -- visually correct in
                     score_display).
       slot 4 (bytes +33..36)  packed small ints/flags [unknown]
       float[8] @+49, float[12] @+65
                     UV repeat scales [inferred]: (1,1) most mats,
                     mm_brick03 (4,3), ss_bigwall (3,12).  Applying
                     them as UV multipliers reproduces the brick/rock
                     tiling in renders.
+97  string   texture TOC name ("" = no texture)
+101 48-byte tail [partially decoded]: u32 0, u8, u8 1, f32 1.0 at
     tail+6, f32 10.0 at tail+24 (39.94 in light.mat), u8 1 at tail+46;
     remaining slots zero in UI samples.
```

Track gem mats have a longer tail containing a second `.mat` name
string (e.g. `gem_red_1.mat`) — recorded as a warning; first texture
string at +97 is still correct **[proven]**.

## 6. Tex (rev 10) — see `docs/milo_ps2_format.md` §4

Plus the empty-filename embedded variant noted in §0.  Reference-only
Tex records (no bitmap) exist only in `multi_compete_fo.milo_ps2`.

## 7. BandLabel (rev 12) **[proven layout]**

```
+0   rev 12
+4   u32 1, u32 1, u32 0            (12-byte header)
+16  string  font stem, e.g. "helveticablackcondensed", "rokk"
+..  u8 0
+..  Transform block (109 bytes)
+..  string  parent (e.g. "splash.view")
+..  ~25-byte block + 9 bytes (u32 0, u32 0, u8 1)
+..  string  text -- often a localisation token
     ("splash_anybutton", "splash_legal", "eg_score") rather than
     literal on-screen text; some labels hold literal text
     ("CHEAT ACCESSED: NAME OF CHEAT.", the loading tip)
+..  65-byte tail:
       +0  u32 =2
       +4  f32 box width      (550 legal, 400 press-start, 280 tip)
       +8  f32 box height     (80, 18, 350)
       +12 f32 scale          (0.68, 1.0, 0.9)
       +16 u32 align flags    (34, 34, 33) [unknown encoding]
       +20 u32                (0 legal, 10 press, 12 tip) [unknown]
       +24 u32 0
       +28 f32                (0; 0.5 for tip)
       +32 f32                (0; 3.0 for tip)
       +36 u8                 (1 legal, 0 others)
       +37 u32 0
       +41 f32 x              (25 legal, 30 press, 35 tip) [unknown use]
       +45 f32 y              (855, 600, 320) [unknown use]
       +49 color RGBA f32x4   (0.753 grey legal, 0.9 press, 0.82 tip)
```

## 8. Text (rev 17, `RndText`) **[proven layout]**

```
+0   rev 17, Object base
+13  u32 3, u32 1, then zero padding to +38
+38  Transform block (ends +147)
+147 string  parent (may be empty, or e.g. "list_song")
+..  string  font file stem with suffix, e.g. "impactor.font",
     "dyingmarker.font" (may be empty in main.milo template texts)
+..  u32 align flags (33 button.txt, 18 song.text) [unknown encoding]
+..  string  literal text ("TEST", "SONG", song titles...)
+..  41-byte tail: color RGBA f32x4, f32[6], u8 0
     floats: [r,g,b,a, w?, scale?, 0, 0, size, 0]
     size (float[8]) is the glyph size in local units:
     button.txt 30, list_song texts 25/26, hud texts 12;
     main.milo template texts have 1.0 with |Z axis| = 22, so the
     on-screen height is size x |Z axis| in all samples [inferred
     from consistent values].  float[4] is a box width when non-zero
     (320 in list.txt).
```

## 9. BandButton (rev 10) **[proven layout]**

```
+0   rev 10
+4   u32 0, u32 1, u32 1, u32 0     (16-byte header -- four u32s,
                                     unlike BandLabel's three)
+20  string  font stem ("impact", "cutout", "hand", ...)
+..  u8 0
+31  Transform block (ends +140)
+140 string  parent group (e.g. "main_buttons.view")
+..  ~25-byte block + 4 bytes
+..  string  linked/neighbour button name (inferred from values,
     e.g. main_career.btn -> "main_quickspin.btn")
+..  u8
+..  string  text (literal "CAREER"/"easy" or token "QUICK_PLAY",
     "CM_PLAY_LIVE_SHOW")
+..  49-byte tail:
       u32 1, f32 width, f32 height, f32 1.0, u32 align (34),
       u32, u32 0, f32 0.5, f32 1.0, u8 1, f32 (-0.05 in main),
       f32 (30), f32 (280 in main)
     Width/height are [proven] per-button box sizes (main career
     310x15, options 270x15; sel_difficulty 140-165 x 50).
```

## 10. TransAnim (rev 6), AnimFilter (1), MatAnim (7), UIList (2)

**Decoded** — see `docs/milo_animation_format.md` for the full layouts,
evaluation semantics and per-screen keyframe/script data.  Summary:
TransAnim = Anim header (u32 4, f32, u32) + target string + rotation
keys (quat+time ×5f32) + translation keys (pos+time ×4f32) + name
string + scale keys (×4f32) + 3 zero bytes **[proven, 277/277]**;
MatAnim = header + mat/name strings + six channels (colour ×5,
alpha ×2, tex-offset/scale/rotation ×4, texture-swap string+time)
**[proven, 173/173]**; AnimFilter = header + anim string + floats
(scale, start, offset, end) + 2 u32 **[proven layout]**; UIList =
type string + colour stream + container-view string + raw tail
**[partial]**.  `tools/milo_anim.py` evaluates these (linear/slerp,
absolute local poses) and renders animated frames;
`tools/milo_scene.py` renders the static rest pose.

## 11. Root Dir tail (segment 0, after the TOC) **[partial]**

`u32` sub-revision first (2 for `PanelDir`, 8 for `RndDir`, 3 for
`BandScoreDisplay`/`BandCrowdMeterDir`, 4 for star/streak dirs), then
class-specific data:

* `PanelDir` (rev 2): `u32 8, u32 16, u32 0`, then property entries
  (`normal_color`, `focus_color`, `selecting_color`, `disabled_color`,
  `focus_scale`, … with colour/number values), then references such as
  `../metacam.milo`, `meta.cam`/`ui.cam`, `ui.env`/`hud.env`, and anim
  names `start` (x3) + `ui_enter` at the very end.  Whether the last
  group is a serialized sub-object list is **[inferred]**.
* `RndDir` (rev 8): `u32 16, u32 0, u32 0, u32 7`, then a series of
  transform-like records (0.7071 quaternion components, values such as
  -90.5, and a recurring `0x005c266e`-like word) **[unknown]**, plus its
  own cam/env references.
* `BandScoreDisplay` (rev 3): `u32 6, u32 16`, then digit-mesh and
  digit-mat name strings.

The tail is recorded in JSON as `root.tail` (subrev, head u32s, strings)
and is not needed for static mesh placement.

## 12. Renderer notes (`tools/milo_scene.py`)

* Static pose only (no TransAnim/MatAnim evaluation — warnings printed).
* Orthographic X/Z projection by default with 640x480 world bounds;
  `--bounds auto` fits mesh world bounds; `--bounds cam` derives bounds
  from the first Cam's fov at the Y=0 plane; `--project perspective`
  uses the first Cam's axes/fov (affine texture interpolation —
  approximate under perspective).
* Draw order: camera depth (world Y, or cam depth in perspective mode),
  tie-broken by Group-tree DFS order (child lists are in draw order,
  e.g. `ss_paper.view` lists the back wall before the setlist pages).
* vc=0 meshes borrow rep geometry (§2).
* Text is drawn with a system font at the object's world translation;
  sizes: Text = tail size x |Z axis|, BandLabel = tail scale x |Z axis|
  x 18 (inferred), BandButton = tail h x tail scale x |Z axis|
  (often an over-estimate — box height, not glyph height).  Localisation
  token texts are drawn verbatim and warned about.
* Textures not embedded in the file are searched in neighbouring
  `image/**/gen` and `textures/**/gen` milos (`--no-external-tex`
  disables), preferring `eng` variants.
* No-texture meshes render as mid-grey quads (vertex/mat colour
  multiply still applied).
