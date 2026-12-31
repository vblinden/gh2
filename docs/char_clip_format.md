# Character rigs and CharClip animation — decoded formats

This document records the reverse-engineering of the original
skinned stage characters (`expanded/char/**`,
`expanded/world/<venue>/gen/<venue>_chars.milo_ps2`) and the
`char_art` ui.bin section baked from them by
`tools/build_char_art.py` (parsers in `tools/milo_char.py`, runtime
in `port/src/char_art.blood` + `port/src/char_stage.blood`).
It supersedes the "not yet decoded" notes in
`docs/char_stage_findings.md`; the segment/TOC/container layout is
in `docs/milo_scene_graph.md`.

Statements are **[proven]** when verified by exact-end parses over
every character/clip file the builder consumes (and by posed
renders matching the bind pose), **[inferred]** otherwise.

## 1. Files

* `char/<outfit>/og/gen/<outfit>.milo_ps2` (root `Character` /
  `BandCharacter`): the character directory — embedded `Tex`s,
  `Mat`s, skinned `Mesh`es (rev 28, as in `docs/milo_scene_graph.md`
  §2 plus the remainder in §4 below), LOD `Group`s (`lod0.grp` /
  `lod1.grp`, or `outfit0_lod0` / `outfit0_lod1` in the *2 outfits),
  `Trans` bone pivots (§2), and rig objects (`CharDriver`,
  `CharIKHand`, `CharUpperTwist`, `CharServoBone`, … — not evaluated
  by the bake beyond what §5 lists).
* `char/<outfit>/anims/gen/<set>.milo_ps2` (root `CharClipSet`):
  `CharClipGroup`s, `CharClipSamples` clips and `CharBone` skeleton
  entries, `CharClipFilter` (§3).  Sets: `<outfit>_main` (body
  clips: idle/stand/extreme/walk/win/lose…), `<outfit>_strum`
  (right-hand strum/pluck one-shots), `<outfit>_fret` (left-hand
  finger poses), `<outfit>_ui`, viseme sets.  Band members and crowd
  have single `<role>_main` sets (`singer_main`, `bass_main`,
  `drummer_main`, `male1_main`, `female_main`, …).
* `char/og/guitars/gen/<guitar>.milo_ps2`: a guitar outfit — a
  `Character` directory holding the guitar meshes (no bone palette;
  rigid, parented to `bone_pos_guitar.mesh`) and the same
  `bone_pos_guitar` / `bone_fret` / `bone_strum` pivot subtree the
  guitarist carries.  `char/og/drums/gen/dw_<venue>_drums.milo_ps2`
  holds a drum kit (rigid meshes + TransAnim/EventTrigger pairings
  for kick/snare/hat/crash, not evaluated).

Segment splitting in these files needs care: `Mesh` strip matrices
are floats and can contain the `0xDEADDEAD` terminator byte pattern
(proven in `char/classic` `classic.61.mesh`, one of the two files
`docs/milo_scene_graph.md` §0 flagged).  `tools/milo_char.py`
therefore walks segments length-aware (Tex by header, Mesh by
parsing the main buffers + remainder, Trans/CharBone/CharClip* by
their parsers) instead of searching for the next terminator.

## 2. Trans pivots and CharBone entries

`Trans` (geometry files, e.g. `bone_pelvis.mesh`) **[proven]**:

```
+0  u32 9, u32 0, empty string, u8 0     (13-byte Object base whose
                                          rev word is the transform rev)
+13 f32[24]  local matrix then world matrix (columns X,Y,Z,T each)
+.. f32 0, f32 0, u8 0
+.. string  parent name ("bone_spine.mesh"; the character/root name
            or "" for roots)
```

`CharBone` (clip sets, e.g. `bone_pelvis.trans`) **[proven]**:

```
+0  u32 2, Object base (13 bytes)
+13 Transform block: u32 9, f32[24] local+world, f32[2], u8
+.. string  parent ("bone_spine.trans", "" for the root)
+.. u8 position_flag, u8 scale_flag, u32 rotation_type, u32 delta_type
    (rotation_type is a channel type: 2 quat, 5 rotz, 9 none;
     delta_type 9 = none on this disc; no f32 weight -- that field
     only exists in the later rev 3)
```

The CharBone locals/worlds are the clip set's *reference* skeleton
(they differ measurably from the character's Trans bind locals —
e.g. crowd pelvis z 34.2 vs 36.5).  The bake uses the character's
Trans locals as bind locals and composes worlds through the Trans
parent chain [proven: bind worlds so composed match the saved
Trans world matrices].  CharBone parent/type flags are recorded by
the parser for completeness; channel types in the clips themselves
are authoritative.

## 3. CharClipSamples / CharClipGroup / CharClipFilter

`CharClipSamples` rev 10 (PS2) **[proven: every baked clip parses
exactly to its segment end]**, laid out as CharClip rev 5 plus
three `CharBonesSamples` sets (all three headers first, then all
three data blocks, sets in order full / one / third):

```
u32 rev=10, u32 clip_rev=5, Object header (u32, string, u8)
f32 start_frame, f32 end_frame, f32 frames_per_sec
    Beat clips: frames are beats, frames_per_sec is beats/sec at
    the authored tempo (~1.667 = 100 BPM); realtime clips (strum /
    fret sets) use the same fields with play_flags time bits set.
u32 flags, u32 play_flags, f32 blend_width, f32 range, u8 relative
u32 transition_count
    per transition: string dest_clip, u32 node_count,
    node_count x (f32 frame_in_this, f32 frame_in_dest)
string enter_event, string exit_event
u32 event_count; per event: f32 frame, string script
    (crowd enter events are "{ $dude 'set_hand' 'clap' }" etc.;
     drummer clips carry hit_snare/hit_hihat events -- not used)
CharBonesSamples header x3:
    u32 channel_count n; n x string channel name ("bone_x.pos",
    ".quat", ".rotx"... sorted by type: pos, scale, quat, rotx,
    roty, rotz, drotx, droty, drotz)
    u32[10] offsets (first channel index per type; offsets[9] == n)
    u32 compression (1 on this disc), u32 sample_count
CharBonesSamples data x3:
    per sample, per channel in header order:
      pos/scale: 3 x f32 (always uncompressed)
      quat:      compression ? 4 x s16 (value / 32767) : 4 x f32
      rot*:      compression ? s16 (value / 1638.4 rad) : f32
```

Sample time mapping: `t = (frame - start) / (end - start)` clamped,
sample index `t * (count - 1)` with linear interpolation between
samples (quaternions are normalised after interpolation in the
pose step).  The `one` set holds a single static sample per clip;
its channels are disjoint from `full`'s in every baked clip
(verified by the builder, overlaps would be reported), so the bake
merges them per channel name (full wins).

`CharClipGroup` rev 1: Object header, u32 count, clip-name strings,
u32 tail (0 or the uninitialised `0xcdcdcdcd`).  `CharClipFilter`:
Object header only.  The CharClipSet root tail (per-clip table,
move_self, recenter lists, type/version) is not decoded — the bake
selects clips by name.

## 4. Mesh skinning remainder

After the main index buffer of a Mesh rev 28, the strip/group
remainder **[proven: exact-end parse for every packed mesh]**:

```
u32 group_count
u8[group_count]  faces per group (consecutive slices of the main
                 index buffer, in order; sums to face_count)
string bone0
if bone0 != "" (skinned mesh):
  string bone1, bone2, bone3        (palette, ""-padded to 4)
  4 x f32[12] offset matrices (columns X,Y,Z,T):
      offset_i = inverse(bind_world(bone_i)) * mesh_world   [proven]
u32 group_count blocks (PS2 platform strip form):
  per group: u32 n_ints, u32 n_shorts, n_ints x u32, n_shorts x u16
  (triangle-strip indices for the PS2 renderer; the main index
   buffer carries the same triangles partitioned by group, which
   is what the bake stores)
```

Skinning (per vertex, weights are the vertex-colour floats):

```
posed = sum_i w_i * (pose_world(bone_i) * offset_i) * v_local
```

with `v_local` the stored mesh-local vertex.  This one formula
covers both body chunks (verts already in bind character space,
mesh world \u2248 identity) and bone-local attachments (hair, eyes,
mic stand: verts around the origin, mesh world at the bone),
because `offset_i` carries the mesh placement into bone space.

## 5. Pose evaluation

From the CharServoBone `PoseMeshes` semantics (confirmed by posed
renders of bind/idle/clap/lighter/drumming poses):

* Start from bind locals (character Trans).
* Channel application, in order (the bake applies `one` under
  `full` per clip by merging channels, then layers clips at
  runtime: guitarist base → strum → fret):
  * `pos` replaces the local translation;
  * `quat` (normalised, column-vector convention
    `R = [[1-2(y\u00b2+z\u00b2), 2(xy-zw), 2(xz+yw)], ...]`) replaces
    the local rotation;
  * `rotx/y/z` replaces the local rotation with the single-axis
    rotation about that milo axis;
  * `scale` rescales rotation rows (no scale channels on this disc).
* `bone_facing.pos/.rotz` root motion is **not** applied by the
  bake (dropped): the runtime placement transform owns the root.
  `bone_pos_guitar.pos/.quat` **is** kept — the guitar prop is
  skinned to that bone with offset
  `inverse(guitar_file_bind_world(bone_pos_guitar)) * mesh_world`;
  the guitarist's and the guitar file's `bone_pos_guitar` locals
  are identical, so this lands the guitar correctly [proven by
  render].
* Worlds compose `world = parent_world * local` through the Trans
  parent chain.  IK servos (hand/fret IK, twists, look-ats, hair,
  lip-sync), driver clip-graph transitions/blending and the
  `set_hand` mesh swapping logic beyond the hand-variant tag are
  **not** evaluated; the runtime layers base/strum/fret clips by
  channel replacement and ping-pongs each clip (see §6).

Characters face **+Y** in bind space (audience cameras sit at -Y):
band members are placed with a \u03c0 yaw about Z so they face the
audience; crowd figures keep yaw 0 (backs to the audience camera,
facing the stage) [proven by bind renders].

## 6. The `char_art` section

Appended after `mesh_art` in ui.bin by `tools/build_char_art.py`
(run last in `tools/build_visual_assets.py`); truncating at the
mesh_art end keeps it idempotent.  Header (128 bytes, LE):
magic `"GHCH"`, u32 version 2, then u32 counts (rigs, bones,
meshes, verts, indices, textures, clips, tracks, names, bindings)
and section-relative offsets (name table, rig/bone/mesh/texture/
clip/track/binding tables, remap blob, vertex/index buffers,
texture data, keyframe data, name blob, hair strands and hair
points).  The entries of `band.bin` are packs of the same format
(`tools/build_band.py`), so all accessors read counts and offsets
from the header.  Full record layouts are
in the builder docstring and `port/src/char_art_meta.blood`;
summaries:

* **Rigs** (64 B): role (0 guitarist, 1 singer, 2 bassist,
  3 drummer, 4 crowd male, 5 crowd female), variant (status sprite
  index for guitarists), bone/mesh ranges, name id, bind height
  and min-z, rig-clip binding range, hair strands.  Baked: the ten guitarist
  outfits `art_meta.SONG_STATUS` uses (alterna1, classic,
  deathmetal1, funk1, glam1, goth2, metal1, punk1, rock2,
  rockabill1; lod1 groups), metal_bass (lod1 incl. its guitar), metal_drummer
  (lod1) + one aligned drum kit, crowd_male01/female01 (lod0).
* **Bones** (64 B): parent index (rig-local, -1 root), name id,
  bind local matrix (12 f32).  Only palette-referenced bones and
  their ancestors are stored (topological order).  The drummer rig
  gains a `__root` pseudo-bone for the rigid kit meshes.
* **Meshes** (240 B): vertex/index ranges (mesh-local indices),
  4 palette bone indices, 4 offset matrices, char texture id
  (+has-alpha flag), hand variant (0 always, 1 clap, 2 fist,
  3 devil, 4 lighter — crowd gesture meshes only).
* **Vertices** (28 B): pos3 f32, normal i8x3+pad, uv2 f32
  (material UV repeat applied at bake), weights u8x4.
  **Indices**: u16 mesh-local.
* **Textures**: milo_art record format (1024-byte RGBA palette +
  8-bit indices, table of offset/w/h/stride), deduped by content,
  box-downscaled to 128 px on the long side for every rig
  (guitarist outfits included — the earlier 64 px guitarist cap
  read muddy at on-stage size; originals are 256 px).
* **Clips** (32 B) + **tracks** (16 B): the shared clip library
  (20 clips, §5 of the builder docstring lists them).  Per clip:
  beats, authored beats/sec, hand variant from the enter event.
  Tracks are keyed by bone *name*; per-rig **bindings** (16 B +
  i16 remap blob) map track -> rig bone index (-1 = bone absent
  in that rig).  Key data: pos f32x3, quat s16x4 (/32767,
  sign-aligned), rot s16 (x1638.4), resampled at 12 keys/sec over
  the authored duration; one-set channels are single-key tracks.
* **`band.bin`**: magic `"GHBD"`, u32 version, counts of fronts,
  guitars and lip tracks, then (offset, length) per entry.  Fronts are
  one-rig packs with clips idle/active/medium/bad/win/lose (lod0: the
  lod1 heads have no jaw weights).  A guitar pack has the meshes on
  bone 0 (`bone_pos_guitar`) plus the guitar's own neck and hand spots,
  which replace the guitarist's.  A lip track is a u8 per 1/30 s: the
  jaw angle of the song's viseme weights (`.voc`: per curve a name and
  keys of time, value and two slopes).

Runtime: `gh.stage_world` poses the band and near crowd from these
clips each frame (beat-scaled, ping-pong looped, strum/fret layered
for the guitarist) and draws them with `gh.charstage`, shaded with
their transformed normals (`gh.charart.shade_for_normal_milo`).  After
the clips, in this order:

1. guitar bones slide to the played fret; **hands** (`CharIKHand`,
   FUN_0017a050): the elbow bends around z, the upper arm swings the
   hand to its spot, the hand takes the spot's place and orientation.
   The base clip's flag bits 22/23 say whether the left/right hand holds
   the guitar;
2. **arm twists** (`CharUpperTwist`, `CharForeTwist` FUN_00175648);
3. **jaw** (front person only) from the lip track;
4. **hair** (`gh.hair`: `CharHair`, FUN_00176f88/FUN_00176a80): strands
   of points with gravity, stiffness, friction and head/shoulder
   collision shapes, 60 steps per second.

The career hub draws the guitarist the same way into a small buffer.
Menus keep the 2.5D status art (`draw_performers`).

## 7. Remaining gaps

* Look-ats (`CharLookAt`), blinking and eyebrows are unposed.
* Clip-graph transitions/blends are replaced by ping-pong loops
  and layered channel replacement (base → strum → fret).
* One outfit per status sprite (no skin/outfit-2 variants) and one
  drum kit for all venues.
* Venue dynamic meshes, cameras and the 2D menu composite are
  unchanged: in menus (2D venue art) the performers stay 2D
  status art, since there is no matching 3D floor to stand on.
