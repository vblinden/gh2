# `mesh_art` ui.bin section — baked .milo_ps2 mesh geometry

Offline pipeline `tools/build_mesh_art.py` (run last by
`tools/build_visual_assets.py` / `tools/build_assets.sh`, after
`build_ui_assets.py` → `build_milo_art.py` → `build_font_art.py`)
parses the curated `.milo_ps2` scenes with `tools/milo_scene.py`
(Mesh rev 28, Mat rev 27, Group/Cam/Text transforms rev 12/17/10;
layouts in `docs/milo_scene_graph.md`) and appends a `mesh_art`
section after `font_art` in `ui.bin`. All pre-existing sections keep
their exact bytes and offsets; the builder truncates any previous
`mesh_art` section and re-appends it, so it is idempotent, and the
Blood loader (`gh.game.load_ui`) copies the section only when fully
present (old `ui.bin` files still load, `mesh_art_loaded` stays 0).

Runtime access is `port/src/mesh_art.blood` (`gh.meshart`, data API
only — rasterisation is `gh.r3d`'s job). Generated committed
metadata: `port/src/mesh_art_meta.blood` (counts, section-relative
buffer offsets, scene node/mesh ranges, name tables).
`Game.mesh_art` in `port/src/state.blood` is exactly
`MESH_ART_BYTES` long; the builder refuses metadata that disagrees.

## Layout (little-endian, section-relative offsets)

Header, 64 bytes:

| off | field |
|---|---|
| 0 | `char[4]` magic `"GHMA"` |
| 4 | u32 version (= 2) |
| 8 | u32 scene_count |
| 12 | u32 node_count |
| 16 | u32 mesh_count (mesh instances) |
| 20 | u32 geom_count (unique geometry-pool entries) |
| 24 | u32 total_verts (pool vertices) |
| 28 | u32 total_indices (pool indices) |
| 32 | u32 vertex_stride (= 28) |
| 36 | u32 node_table_off (= 64) |
| 40 | u32 mesh_table_off |
| 44 | u32 geom_table_off |
| 48 | u32 vertex_buf_off |
| 52 | u32 index_buf_off |
| 56 | u32 anim_table_off (v2: first anim descriptor) |
| 60 | u32 particle_table_off (v2) |

Node table — `node_count × 132` bytes, one record per
Group/Mesh/Cam/Text/BandLabel/BandButton object in TOC order within
its scene (node kinds 0..5 in that order):

| off | field |
|---|---|
| 0 | u32 kind |
| 4 | u32 scene |
| 8 | i32 parent node (−1 = scene root; Group child lists are authoritative, saved parent string is the fallback) |
| 12 | i32 mesh instance index for Mesh nodes, else −1 |
| 16 | u32 flags (bit 0: saved world matrix was all-zero; world field holds the local matrix instead) |
| 20 | u32 draw_order (DFS through Group child lists within the scene; orphans last in TOC order — a permutation of `0..scene_node_count`) |
| 24 | f32[12] local matrix, columns X,Y,Z,T as saved |
| 72 | f32[12] world matrix, columns X,Y,Z,T as saved |
| 120 | f32 cam_near, f32 cam_far, f32 cam_fov (Cam nodes: cam-tail slots 0–2, inferred; else 0) |

Mesh instance table — `mesh_count × 120` bytes, one per Mesh object
in TOC order per scene:

| off | field |
|---|---|
| 0 | u32 node |
| 4 | i32 geom (−1 = no geometry) |
| 8 | u32 scene |
| 12 | u32 vertex_count, 16 u32 index_count (of the geometry) |
| 20 | i32 texture_id (canonical `milo_art_meta.TEX_IDS` index; −1 = none or not packed in milo_art — name kept in metadata) |
| 24 | u32 alpha_mode (0 opaque, 1 translucent, 2 additive — heuristic below) |
| 28 | u32 flags: bit0 rep instance (geometry borrowed from rep mesh), bit1 external/unmapped texture, bit2 black-mask texture, bit3 no texture, bit4 no geometry, bit5 dynamic venue mesh (drawn live, not cached), bits6-8 dynamic kind (1 generic, 2 light, 3 flame, 4 crowd, 5 smoke, 6 prop; `gh.meshart.DYN_KIND_*`) |
| 32 | f32[4] mat_color (Mat colour_a RGBA; 1,1,1,1 without a Mat) |
| 48 | f32[2] uv_scale (Mat UV repeat; 1,1 without a Mat) |
| 56 | f32[4] uv_bounds (raw stored UV min/max of the geometry) |
| 72 | f32[3] local_bounds_min, 84 f32[3] local_bounds_max |
| 96 | f32[3] world_bounds_min, 108 f32[3] world_bounds_max (geometry under the node's world matrix) |

Geometry pool table — `geom_count × 24` bytes
(u32 vertex_start, u32 vertex_count, u32 index_start, u32
index_count, u32 flags, u32 reserved). Dedupe key is the SHA-256 of
the stored vertex bytes plus the u16 index bytes, first occurrence
(scene/TOC order) wins. This covers rep instances (a Mesh with
`vertex_count = face_count = 0` borrows its `rep_name` mesh's
geometry, keeping its own transform/material — followed through rep
chains) and identical geometry shared across scenes (e.g. the
`main_wall.mesh` brick wall in splash/main/sel_difficulty/career).

Vertex buffer — `total_verts × 28` bytes. Source vertices are
pos3/normal3/colour4/uv2 as f32×12 (48 bytes); stored compactly:

| off | field |
|---|---|
| 0 | f32[3] position (local space, as saved) |
| 12 | i8[4] normal xyz = round(clamp(−1,1)·127), w = 0 |
| 16 | u8[4] colour RGBA = round(clamp(0,1)·255) |
| 20 | f32[2] uv (raw, before material UV repeat) |

Index buffer — `total_indices` u16, 3 per face.

Anim track table (v2, after the index buffer) — 50 descriptors ×
40 bytes, then 600 sample records × 64 bytes. One track per
packed dynamic-flagged venue mesh that has an authored
TransAnim (targeting the mesh or an ancestor Group, through its
preferred AnimFilter — "okay" excitement variants win ties) and/or
a MatAnim on its material:

| off | field |
|---|---|
| 0 | u32 mesh instance |
| 4 | u32 sample_count (12) |
| 8 | u32 period_ms (frame range at 30 fps, clamped 250..30000) |
| 12 | u32 mode (0 clamp, 1 loop, 2 shuttle; unfiltered ambient venue anims default to loop) |
| 16 | u32 sample_off (record index into the sample buffer) |
| 20 | u32 has_mat (samples carry MatAnim colour) |
| 24 | 4× u32 reserved (0) |

Sample record: f32[12] offset matrix (milo columns X,Y,Z,T —
`composed(t) * inverse(composed(rest))` over the mesh's parent
chain with the animated node's evaluated key pose, so rest is
identity and the runtime applies `offset * saved_world`) +
f32[4] material RGBA (MatAnim colour/alpha at the sample phase,
rest colour when no MatAnim). Tracks whose authored path leaves
the stage (>1200 units translation) and identity tracks with no
material variation are dropped (runtime keeps the procedural
envelope). `gh.scene_render.venue_anim_model_in` lerps samples
by `venue_anim_phase(period, mode, anim_ms)`.

Particle table (v2, after the samples) — 51 records × 40 bytes,
one per venue ParticleSys emitter (≤20 per venue, TOC order):
u32 scene, i32 texture_id (emitter material's milo_art texture,
−1 unmapped), u32 kind (0 flame/fire, 1 smoke/fog/haze/dust,
2 spark, 3 dust, 4 glow/flare/lens, 5 other — from the emitter
name), u32 reserved, f32[3] world position (milo; the emitter
parent object's saved world translation — parent = first
`.grp`/`.mesh` string in the ParticleSys segment), f32
size_hint (0), 2× u32 reserved. ParticleSys bodies are not
decoded; `gh.scene_render.draw_venue_particles_in` spawns a
deterministic 3-puff billboard pool per emitter (kind-parameterised
lifetime/rise/alpha) at the decoded positions.

## Scenes packed (31)

Track first, then UI, then HUD, then the eight baked 3D venue stages
(`world/battle`, `world/small2`, `world/big`, `world/theatre`,
`world/fest`, `world/arena` at indices 23-28, then `world/small1`
and `world/stone` at 29/30 so the original six keep their indices;
all eight venues use their 3D stage in gameplay, with the 2D
`gh.stageart` composite only as the missing/invalid-data fallback)
-- scene indices in
`SCENE_IDS` order
(`"<category>/<stem>"`; `meshart.scene_index` also accepts the bare
stem). Counts (nodes = Group/Mesh/Cam/Text/BandLabel/BandButton):

| scene | source | nodes | meshes |
|---|---|---:|---:|
| track/track | track/gen/track.milo_ps2 | 139 | 106 |
| ui/splash | ui/gen/splash.milo_ps2 | 9 | 5 |
| ui/main | ui/gen/main.milo_ps2 | 23 | 10 |
| ui/loading | ui/gen/loading.milo_ps2 | 14 | 6 |
| ui/endgame | ui/gen/endgame.milo_ps2 | 30 | 11 |
| ui/sel_song | ui/gen/sel_song.milo_ps2 | 13 | 8 |
| ui/sel_song_quickplay | ui/gen/sel_song_quickplay.milo_ps2 | 25 | 20 |
| ui/sel_difficulty | ui/gen/sel_difficulty.milo_ps2 | 16 | 5 |
| ui/career | ui/gen/career.milo_ps2 | 29 | 5 |
| ui/sel_venue | ui/gen/sel_venue.milo_ps2 | 49 | 28 |
| ui/button | ui/gen/button.milo_ps2 | 1 | 0 |
| ui/list_song | ui/gen/list_song.milo_ps2 | 7 | 2 |
| ui/list_song2 | ui/gen/list_song2.milo_ps2 | 7 | 2 |
| ui/stars | ui/gen/stars.milo_ps2 | 1 | 0 |
| ui/picture | ui/gen/picture.milo_ps2 | 3 | 3 |
| ui/picture_venue | ui/gen/picture_venue.milo_ps2 | 1 | 1 |
| ui/picture_endgame | ui/gen/picture_endgame.milo_ps2 | 1 | 1 |
| ui/helpbar | ui/gen/helpbar.milo_ps2 | 9 | 7 |
| hud/hud | hud/gen/hud.milo_ps2 | 85 | 54 |
| hud/crowd_meter | hud/gen/crowd_meter.milo_ps2 | 21 | 15 |
| hud/star_meter | hud/gen/star_meter.milo_ps2 | 22 | 18 |
| hud/score_display | hud/gen/score_display.milo_ps2 | 8 | 7 |
| hud/streak_display | hud/gen/streak_display.milo_ps2 | 17 | 16 |
| world/battle | world/battle/og/gen/battle_geom.milo_ps2 | 106 | 68 |
| world/small2 | world/small2/og/gen/small2_geom.milo_ps2 | 173 | 84 |
| world/big | world/big/og/gen/big_geom.milo_ps2 | 327 | 186 |
| world/theatre | world/theatre/og/gen/theatre_geom.milo_ps2 | 269 | 123 |
| world/fest | world/fest/og/gen/fest_geom.milo_ps2 | 382 | 189 |
| world/arena | world/arena/og/gen/arena_geom.milo_ps2 | 341 | 187 |
| world/small1 | world/small1/og/gen/small1_geom.milo_ps2 | 276 | 65 |
| world/stone | world/stone/og/gen/stone_geom.milo_ps2 | 220 | 93 |

Totals: 2624 nodes, 1325 mesh instances (243 rep instances, 0 without
geometry among packed instances; 904 venue meshes are curated out,
see Limitations; 79 of the packed venue meshes are dynamic-flagged,
see below), 887 unique geometries, 91936 pool vertices from
175503 source vertices, 228996 pool indices from 145390 source faces.
Section size **3,601,360 bytes** (header 64 + nodes 346,368 + meshes
159,000 + geoms 21,288 + vertices 2,574,208 + indices 457,992 + anim
descriptors 2,000 + anim samples 38,400 + particles 2,040), appended
at file offset 27,560,340 (after prefix+milo_art+font_art).
Authored animation (v2): 50 of the 79 dynamic meshes carry tracks
(600 samples); 51 particle emitters are packed. `Game` is
~35.7 MiB including the `venue_cache` backdrop buffer
(`state.blood`); no quantisation beyond the vertex record was needed.

## Texture mapping and alpha modes

A mesh's Mat texture is mapped with exactly `build_milo_art.py`'s
qualified-ID rules (ui: `<scene-stem>_<tex-stem>`, hud: `hud_<tex>`,
track: `track_<tex>`, world: `world_<venue>_<tex>`), first by TOC texture name, then by the
embedded Tex filename (e.g. track_surface meshes resolve to
`track_metal1_keep`); aliases resolve to canonical indices. 1268 of
1276 textured mesh instances map (all venue meshes map since the
venue textures were curated into milo_art, including small1/stone).
The 8 unmapped (texture_id = −1, flag bit1,
name + qualified id kept in `MESH_TEX_NAMES`/`MESH_TEX_QUALIFIED`,
mesh still packed):

- external references (no Tex object in the scene file):
  `hud/hud` youwin.mat→youwin.tex, `ui/loading`
  loading_word.mat→loading_word_gw2.tex, `ui/endgame`
  newspaper_logo.mat→newspaper_logo_gw.tex,
  `ui/sel_song` + `ui/sel_song_quickplay` setlist_top.mat→setlist_top.tex
  (the same class of external-TEX reference as `multi_compete_fo`,
  which is not a curated mesh scene here);
- embedded but not curated into milo_art: `ui/endgame`
  winner_photo0.tex (empty-filename Tex), `ui/picture_venue`
  picture_venue.tex, `ui/picture_endgame` pic_photo.tex.

Alpha mode is a heuristic, stored per mesh: **additive (2)** when
the texture stem contains `_add`; else **translucent (1)** when the
decoded embedded texture has any alpha < 250 or the Mat colour
alpha is < 0.999; else **opaque (0)**. (In this corpus the `_add`
mats — now-ring/smasher `_1` variants — are only referenced from
MatAnim tails, never directly by a Mesh, so no packed mesh instance
is additive today; translucent 328, opaque 997.) The black-mask
flag marks textures whose opaque pixels are all
near-black with a non-black Mat colour — the `milo_scene.py`
renderer heuristic under which those textures take the Mat colour
as foreground (score digits etc.).

## Limitations

- **Rest pose for static geometry; sampled authored tracks for
  the venue dynamic subset (v2).** Nodes carry the saved
  local/world matrices, exactly like `milo_scene.py`'s static
  renderer, and the static pass is unchanged. For dynamic-flagged
  venue meshes the builder additionally samples the best authored
  TransAnim (mesh or ancestor-Group target, AnimFilter-mapped,
  "okay" excitement variant preferred) into offset-matrix tracks
  and the material's MatAnim colour channel (see the v2 tables
  above); `gh.scene_render` evaluates those tracks live and falls
  back to per-kind procedural envelopes where no track is packed
  (29 of 79 dynamic meshes: no direct/group TransAnim, only
  `""`-target or group-filter anims whose ownership is
  unresolved). ParticleSys bodies and MeshAnim morphs are not
  decoded: emitters contribute position/texture/kind only, and
  their puffs are deterministic port billboards. Track sampling
  is 12 uniform samples over the filter/key range at an assumed
  30 fps rate (the file stores no rate; venue scripts drive
  these anims continuously), so fast one-shot keys (speaker
  pumps) are smoothed — those meshes are mostly not packed.
- **Strips dropped.** The strip/aux remainder after each mesh's
  main index buffer is not stored (the renderer never needed it).
- **Quantisation.** Normals to i8/127 and vertex colours to u8
  (positions and UVs stay f32). Dedupe is by stored bytes, so
  geometry differing only below that quantisation merges.
- **No texture pixels here.** Textures stay in the milo_art section;
  unmapped meshes above need their texture packed (or an external
  lookup) before they can render textured.
- **Venue scenes are curated subsets.** Each `world/<venue>` scene
  packs static stage/backdrop/amp/props meshes inside the venue's
  stage Y zone (`VENUE_Y_ZONE` in `build_mesh_art.py`) with
  >= 10 vertices, <= 1600 faces (stone's scaffold/stones need the
  raised cap; the static pass is cached once) and no >3000-unit
  surround span. Animated/FX/crowd meshes (speaker cones, flames,
  smoke, sparks, glow/beam planes, tentacles, particles, ...) are
  not in the static pass; a budgeted subset (<=64 meshes /
  <=3500 faces per venue, priority crowd > flame > smoke > light >
  prop > TransAnim-target, crowd planes reaching into the audience
  zone) is packed with the dynamic flag + kind instead (79 meshes
  total: battle 2 light, big 2 light, theatre 2 flame/4 smoke/
  1 light, fest 4 smoke, arena 46 prop/4 crowd/1 light, small1
  1 smoke/1 light, stone 8 crowd/3 prop UFOs; small2 has none).
  Excluded even from the dynamic subset: speaker cones (pump is
  invisible at backdrop distance), bleacher *structures* (battle's
  spans cross the camera plane; bleacher_folk figure planes stay),
  backdrop haze planes (`smoke_plane`, which would wash the
  centre out when drawn depth-less), and the `crowd_area` floor.
  small1 additionally drops its chain-link crowd-barrier front
  panels, spider-light lamps, the striped `tunnel.2` floor border,
  the duplicate `web01` backdrop, two wall-less decals, and any
  mesh whose world Y span exceeds 170 units (long tunnel/poster/
  floor set-pieces authored for orbiting cameras project as
  floating slabs from the fixed wide camera); stone drops its
  >3000-span sky/backdrop shells by the span rule. Arena's
  unparseable `sparks_emitter.mesh` is dropped by the same name
  filter; any other venue parse error aborts the build. Gameplay
  renders the static venues with per-venue cameras in
  `gh.scene_render`: the static `venue_camera` poses (calibrated
  against the decoded CamShot poses) are the fallback, and the
  CamShot director (`venue_director_*`, shots packed by
  `tools/build_venue_shots.py` into `venue_shots_meta.blood`)
  cycles the wide authored shots every 10 s with quantised
  first→last pose interpolation — the backdrop is cached in
  `Game.venue_cache` keyed by (venue, director step), so it
  re-renders only on a director cut/step (see
  `docs/milo_animation_format.md` §11). Dynamic meshes are
  drawn live over that cache every frame
  (`draw_venue_dynamic_director_in`, no depth test — the cache is
  colour-only, so animated content is a foreground layer): meshes
  with packed tracks evaluate their authored TransAnim offset +
  MatAnim colour (`venue_anim_model_in`); the rest keep per-kind
  procedural envelopes (crowd beat-bob, flame flicker, smoke
  drift, searchlight pulse+yaw sweep, UFO/tentacle sway). Decoded
  ParticleSys emitters add deterministic billboard puffs
  (`draw_venue_particles_in`), plus the 2D searchlight/smoke
  sprite overlay (`gh.stageart.draw_dynamic_lights`).
- **Band characters are not 3D.** The originals are skinned
  bone-segmented characters (`expanded/char/<outfit>/og/gen/*.milo_ps2`:
  100+ bone-local mesh pieces per outfit plus CharDriver/IK/servo
  rigs and per-character animation milos). Baking a rest-pose
  snapshot would ship bind-pose figures with no limb animation and
  cost ~5-8k vertices + a texture curation per role, so gameplay
  keeps the 2D band: drummer/singer/bassist silhouettes plus the
  guitarist carrying the original status-art render for the song's
  outfit (`gh.draw.draw_status` over the silhouette, see
  `guitarist_billboard_rect` in game.blood) as the closest packed
  original character art.
  (`draw_venue_dynamic_in`, no depth test — the cache is
  colour-only, so animated content is a foreground layer) with
  per-kind procedural envelopes (crowd beat-bob, flame flicker,
  smoke drift, searchlight pulse+yaw sweep, UFO/tentacle sway;
  authored TransAnim/MatAnim keys are not evaluated), plus the
  2D searchlight/smoke sprite overlay (`gh.stageart.
  draw_dynamic_lights`) for atmospheric light beams.
- **Band characters are not in mesh_art** (they live in the
  separate `char_art` section: skinned rigs with bone palettes,
  offset matrices and baked CharClip keyframes, posed at runtime
  by `gh.charstage`).  See `docs/char_clip_format.md`; the 2D
  status-art band remains the fallback when `char_art` is absent
  or the venue is drawn in 2D (menus).
- Cam near/far/fov are the inferred cam-tail slots 0–2 (see
  `docs/milo_scene_graph.md` §4); UI scenes reference the external
  `metacam.milo` camera and carry no Cam node of their own.

## UI screens: exact-ortho painter + text records

The menu screens (splash/main/difficulty/career hub/venue tapes/
setlist/loading wall/endgame) render their baked UI scenes live
through `gh.scene_render.draw_ui_backdrop_g` (whole scene, cached
in `Game.ui_cache` keyed by scene+mode, blitted per frame) and
`draw_ui_mesh_exact_in` (single meshes: loading wall, venue corner
tapes). The framing is the authored UI space, not bounds-fit:
milo X[-320,320] Z[-240,240] → 960×540 as
`x = 480 + 1.5·X, y = 270 − 1.125·Z` (non-uniform ortho,
`ui_exact_view_proj_in`), so rotated tape/paper/doodle quads land
at their authored poses. Draw order is the authored DFS Group
child order (node `draw_order`) with depth-none/no-cull materials
(`draw_mesh_ui_in`): several UI layers share a milo Y (endgame
wall/newspaper both Y=0), so painter order — not the z-buffer —
decides visibility, matching the `milo_scene.py` renderer.
Meshes whose texture is not packed in milo_art (loading_word,
setlist_top, newspaper_logo, winner_photo0) are skipped (they
would render as flat tint quads); the screens composite the eng
word/photo art over those rects. Animated elements (loading
tape/wings/word, venue carousel, splash bob) stay port-driven
blits over the static scene.

Text comes from the TEXTREC_* records in `ui_layout_meta.blood`
(generated by `tools/build_ui_layout.py`): every
Text/BandLabel/BandButton of the curated UI scenes with packed
`gh.font_art` face index, raw text, screen centre/box, font_art
SIZE_X/SIZE_Y, packed colour, decoded alignment and screen
rotation (milli-degrees). Six faces the UI records reference were
appended to the font_art section (indices 13–18: cutout, tapeworm,
dyingmarker, impact, hand, stars; cutout stores RGBA for its baked
shadow). `gh.ui_mesh_text.draw_record[_named/_dy]` draws them
(non-uniform XY sizes + rotation in `gh.font_art`), and
`draw_button_record` applies the decoded PanelDir focus scales
(main 1.075, endgame 1.2). Dynamic labels (scores, cash, tips,
headline) pass live text overrides at the authored
centre/font/size. Size derivation and its limits are documented
in `tools/build_ui_layout.py` (`text_records`).

## Verify

```bash
python3 tools/build_visual_assets.py   # ... + build_mesh_art.py last
python3 tools/build_art_meta.py
# in port/: blood check && blood test, ./build-web.sh, ./build-native-macos.sh
```

Re-running `build_mesh_art.py` is byte-idempotent for `ui.bin` and
`mesh_art_meta.blood`.
