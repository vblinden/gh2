# Character / band / crowd staging — investigation and implementation

## What the original stage performers are

Per-venue staging lives in `expanded/world/<venue>/gen/<venue>_chars.milo_ps2`
(object bodies mostly undecoded, but the TOC/strings are clear):

- `BandCharacter guitarist0/guitarist1` -> a per-song outfit char
  (e.g. battle: `alterna1`, `glam1`), `Character singer` ->
  `char/metal_singer`, `bassist` -> `char/metal_bass`,
  `drummer` -> `char/metal_drummer`, each with `start_<role>.way`
  waypoints and `band.env` (char_high_left_SOLO / char_low_right /
  rim_lighting lights).
- `WorldCrowd crowd` with `crowd_area.mesh` + `Character
  crowd_female01..04` / `crowd_male01..04`
  (`char/crowd/og/crowd_*.milo_ps2`, `crowd.env` left/right/back
  lights, excitement_level / lighter modes).

## Why the obvious 3D bake does not work (yet)

`expanded/char/<outfit>/og/gen/<outfit>.milo_ps2` (and the band
members above) are **skinned** meshes:

- The saved pose is a T-pose **bind pose**: rendering the LOD meshes
  with their saved world matrices (as `tools/milo_scene.py --render`
  does) gives arms-out fragments, not a performance pose. Most
  chunks' vertices are already in bind model space; a few
  (hair_top, eye, guitar, mic_stand) are bone-local and are placed
  by their mesh world matrix.
- The vertex "colour" floats (slots 6..9 of the 12-float vertex)
  are **bone weights**, not colours (e.g. `0,1,0,0`): this is why
  naive renders of the char milos come out near-black.
- Each mesh's strip remainder (dropped by `build_mesh_art.py`)
  starts with a strip count, then per strip a byte and a **bone
  palette** (bone names such as `bone_L-hand.mesh`), followed by
  reconstructed PS2 strip data — the weight slots index that
  palette per strip, so a posed bake must go through the strips.
- Bone pivots *are* recoverable: `Trans` objects (`bone_*.mesh`)
  are a 13-byte header, 24 floats (local/world matrices, no second
  rev word), 8 tail bytes and a parent-name string; e.g. crowd
  `bone_pelvis` world T `(0,0,36.5)`, `bone_head` `(0,0,61.2)` —
  a coherent bind skeleton.
- The performance poses are in the separate clip files
  (`char/<outfit>/anims/gen/*_{main,strum,fret,ui}.milo_ps2`,
  `char/crowd/anims/gen/*_main.milo_ps2`): `CharClipGroup` /
  `CharClipSamples` (`idle`, `sync_head_bang`, `win`, `lose`, …),
  `CharBone` (`bone_*.trans`), `CharClipFilter`. **Nothing in this
  tree decodes CharClipSamples/CharBone key data yet**, so a true
  posed bake needs that reverse-engineering first (plus the strip
  skinning above). Estimated separately; not attempted here.

Venue `*_geom.milo_ps2` crowd meshes do not fill the gap either:
they are bleacher structures and flat `median_people` billboard
planes far from the stage, and the mesh builder deliberately
curates crowd/bleacher meshes out of the baked venue scenes.

## Implemented instead: original status renders as 2.5D performers

Per the task fallback, `port/src/char_stage.blood` (`gh.charstage`)
draws the already-packed original `status_*_keep.png` full-body
outfit renders (64x128, ui.bin prefix — zero new asset bytes):

- **Guitarist** = the played song's outfit sprite
  (`art_meta.SONG_STATUS`), **singer/bassist/drummer** = fixed
  distinct outfit sprites (rock20/glam20/metal20), shifted by one
  on the rare songs where the hero shares that outfit, so the
  same character never appears twice in the band.
- Slots match the previous silhouette staging (front-row feet on
  the horizon y=124, centres x=372/480/594; drummer rear-centre,
  smaller and alpha-faded, mostly behind the singer), drawn
  back-to-front over the venue stage / 3D venue cache in
  `gh.game.draw_background` for both live gameplay and menus.
- Instrument props drawn over the sprites: guitar/bass body +
  neck (mirrored), singer mic stand, drummer kit with tom heads.
- Animation from the existing beat pulse (`(anim_ms/30) % 40`):
  guitarist bounce + strum dip, singer sway, bassist headbang,
  drummer double-time bob; amplitude roughly doubles live vs
  menus and grows further on streak/star-power (excited).
- **Crowd on 3D venues**: the baked 3D stage cache contains no
  crowd, so `gh.stageart.draw_crowd_strip` now draws the packed
  `world_crowd*` figure strips (animated bob, excitement-aware)
  over the cache each frame; the 2D venues already drew them via
  `draw_stage_layers`. Cost is the same strip tiling the 2D path
  always paid (plus four small status sprites, ~12k px samples) —
  the expensive venue rasterisation stays cached.
- **Career hub**: `gh.charstage.draw_hub_preview` adds an animated
  full-body outfit preview (with guitar prop) under the hub photo
  in `gh.ui_flow.draw_hub`. Photo/status fallbacks are unchanged
  when the extra art is absent (the procedural silhouette path in
  `draw_background_procedural` is untouched).

Fallbacks: without `milo_art` the background keeps the procedural
stage + silhouettes; without status art `draw_status` paints
nothing (transparent texels), so performers simply disappear
rather than showing black boxes.

## Remaining gaps

- **Update (g2-charclip): true posed 3D band members are now
  implemented.** CharClipSamples/CharBone/Trans and the Mesh
  strip remainder (bone palettes + offset matrices + PS2 strip
  blocks) are decoded in `tools/milo_char.py`; poses are baked
  into the `char_art` ui.bin section by
  `tools/build_char_art.py` (15 rigs: 10 guitarist outfits,
  singer, bassist, drummer + kit, crowd male/female01; 20 clips)
  and posed/skinned at runtime in `port/src/char_stage.blood`
  over the 3D venues + hub preview, with the status-art band
  retained as the fallback.  Full format: `docs/char_clip_format.md`.
  Remaining approximations are listed there §7 (no IK servos,
  ping-pong clip loops instead of transition graphs, one guitar /
  one kit / metal_singer only, menus stay 2D).
- Band members are fixed outfit sprites (no per-outfit
  singer/bassist/drummer variants exist in status art), and
  sprites are static poses animated only by whole-body
  bob/sway/dip (no limb articulation).
- Crowd figures are the original texture strips, not the
  individual `crowd_male/female01` 3D figures (same skinning
  blocker); raised-arm/lighter crowd variants from the clip
  names (`*_lighter_*`, `*_clap*`) are not wired.
