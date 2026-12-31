#!/usr/bin/env python3
"""Pack original .milo_ps2 mesh geometry into a trailing ui.bin section.

Reads the curated scene set below with the canonical scene parser in
tools/milo_scene.py (Mesh rev28 vertices, Mat rev27 textures/colour/
UV repeat, Group transforms; see docs/milo_scene_graph.md) and appends
a new `mesh_art` section AFTER font_art in port/assets/ui.bin (and
port/web/data/ui.bin). All existing sections (header/fonts/logos/
status/posters/photos/surfaces/pictures/milo_art/font_art) keep their
exact bytes and offsets; this tool truncates any previous mesh_art
section and re-appends it, so it is idempotent. Run after
build_font_art.py (build_visual_assets.py does: build_ui_assets ->
build_milo_art -> build_font_art -> build_mesh_art). If ui.bin does
not yet hold the prefix+milo_art+font_art bytes, build_font_art.main()
is run first to rebuild them.

Full format documentation: docs/mesh_art_format.md. Summary:

  Header (64 bytes, little-endian):
    +0  char[4] magic "GHMA"
    +4  u32 version (=2; v2 appends anim/particle tables, header
                      +56/+60 carry their section-relative offsets)
    +8  u32 scene_count
    +12 u32 node_count
    +16 u32 mesh_count        (mesh instances, TOC order per scene)
    +20 u32 geom_count        (unique entries in the geometry pool)
    +24 u32 total_verts       (vertices in the pool)
    +28 u32 total_indices     (indices in the pool)
    +32 u32 vertex_stride     (=28)
    +36 u32 node_table_off    (section-relative, =64)
    +40 u32 mesh_table_off
    +44 u32 geom_table_off
    +48 u32 vertex_buf_off
    +52 u32 index_buf_off
    +56 u32 reserved0, +60 u32 reserved1

  Node table (node_count x 132 bytes), one record per Group/Mesh/Cam/
  Text/BandLabel/BandButton object in TOC order within its scene:
    +0  u32 kind     0 Group, 1 Mesh, 2 Cam, 3 Text, 4 BandLabel, 5 BandButton
    +4  u32 scene    scene index
    +8  i32 parent   parent node index, -1 = scene root
    +12 i32 mesh     mesh instance index for Mesh nodes, else -1
    +16 u32 flags    bit0: saved world matrix was all-zero, world field
                     holds the local matrix instead (renderer fallback)
    +20 u32 draw_order  DFS order through Group child lists within the
                     scene (orphans last, in TOC order)
    +24 f32[12] local matrix  (columns X,Y,Z,T, as saved)
    +72 f32[12] world matrix  (columns X,Y,Z,T, as saved)
    +120 f32 cam_near, +124 f32 cam_far, +128 f32 cam_fov
                     (Cam nodes only; slots 0..2 of the cam tail,
                     inferred near/far/fov, else 0)

  Mesh instance table (mesh_count x 120 bytes), one per Mesh object:
    +0  u32 node, +4 i32 geom (-1 = no geometry), +8 u32 scene
    +12 u32 vertex_count, +16 u32 index_count (of the geometry)
    +20 i32 texture_id  canonical milo_art TEX_IDS index, -1 = none /
                     not in milo_art (name kept in the metadata)
    +24 u32 alpha_mode  0 opaque, 1 translucent, 2 additive (heuristic,
                     see below)
    +28 u32 flags    bit0 rep instance (geometry borrowed from the
                     rep mesh), bit1 external/unmapped texture,
                     bit2 black-mask texture, bit3 no texture,
                     bit4 no geometry
    +32 f32[4] mat_color    Mat color_a RGBA (1,1,1,1) when no Mat
    +48 f32[2] uv_scale     Mat UV repeat (1,1) when no Mat
    +56 f32[4] uv_bounds    raw stored UV min/max of the geometry
    +72 f32[3] local_bounds_min, +84 f32[3] local_bounds_max
    +96 f32[3] world_bounds_min, +108 f32[3] world_bounds_max
                     (geometry bounds under the node's world matrix)

  Geometry pool table (geom_count x 24 bytes), deduplicated:
    +0 u32 vertex_start, +4 u32 vertex_count,
    +8 u32 index_start, +12 u32 index_count, +16 u32 flags, +20 u32 reserved
    Dedupe key is the SHA-256 of the stored vertex bytes plus the
    u16 index bytes, so meshes sharing stored geometry (including
    rep instances, which borrow their rep mesh's geometry but keep
    their own transform/material) store it once. First occurrence in
    scene/TOC order wins.

  Vertex buffer (total_verts x 28 bytes), source vertex layout is
  pos3/normal3/color4/uv2 f32x12 (48 bytes):
    +0  f32[3] position (local space, as saved)
    +12 i8[4]  normal xyz quantized round(clamp(-1,1)*127), w=0
    +16 u8[4]  colour RGBA quantized round(clamp(0,1)*255)
    +20 f32[2] uv (raw, before the material UV repeat)

  Index buffer: total_indices u16 little-endian, 3 per face.

Texture mapping: a mesh's Mat texture name is mapped to a milo_art
texture index with exactly build_milo_art's qualified-ID rules
(ui: "<scene>_<tex>", hud: "hud_<tex>", track: "track_<tex>"),
trying the TOC texture name first, then the embedded Tex filename;
aliases in milo_art_meta resolve to their canonical index. Textures
not packed in milo_art (external references such as youwin.tex,
loading_word_gw2.tex, newspaper_logo_gw.tex, setlist_top.tex, the
empty-filename winner_photo0.tex, and the picture* scenes' embedded
textures, which build_milo_art does not curate) get texture_id=-1
with the name/qualified-id kept in mesh_art_meta.blood; the mesh is
still packed. Alpha mode is a documented heuristic: additive when
the texture stem contains "_add", else translucent when the decoded
embedded texture (if any) has any alpha < 250 or the Mat colour
alpha is < 0.999, else opaque. The black-mask flag marks textures
whose opaque pixels are all near-black while the Mat colour is not
(the milo_scene renderer heuristic: score digits etc. take the Mat
colour as foreground).

Animations: nodes keep their saved rest-pose local/world matrices
(the static pass is unchanged), but v2 appends authored venue
animation tracks after the index buffer: for each packed
dynamic-flagged venue mesh, the best authored TransAnim targeting
the mesh or an ancestor Group (through its AnimFilter when one is
present; excitement variants prefer the "okay" filter -- see
_venue_anim_candidates) is
sampled at 12 uniform frames and baked as offset matrices relative
to the mesh's saved world pose, plus the material's MatAnim colour
channel when present; ParticleSys emitters are packed with their
parent world position, material texture and a name-derived kind
(the ParticleSys bodies themselves are not decoded -- see docs).
The strip/aux remainder after each mesh's index buffer is not
stored (the main index buffer precedes it).

Venue world scenes (appended last, scene ids "world/<venue>") are
curated harder than the UI/track scenes, because a whole
world/<venue>/og/gen/<venue>_geom.milo_ps2 stage is 10k-27k source
vertices and the port rasterizes it for the gameplay backdrop: only
static stage/backdrop/amp/props meshes in the venue's stage Y zone
(VENUE_Y_ZONE below; milo Y is forward, so the zone spans the stage
front to just behind the backdrop) with >= 10 resolved vertices,
<= 1600 faces and no world-bounds span over 3000 units (giant sky/
surround shells) are packed as static backdrop meshes. Animated/
FX/crowd meshes (names matching VENUE_SKIP_NAME_SUBSTRINGS: speaker
cones, crowd/bleacher figures, flames, smoke, sparks, glow/beam
planes, tentacles, particles, ...) are not in the static pass, but
a budgeted subset (VENUE_DYNAMIC_BUDGET_*: live-drawn
searchlights/glow, flames, smoke, crowd planes, UFO/octopus props
and TransAnim-target props, crowd planes reaching into the
audience zone) is packed with MESH_FLAG_DYNAMIC + a VENUE_DYN_*
kind in bits 6..8 and drawn live over the cached backdrop by
gh.scene_render.draw_venue_dynamic_in (authored TransAnim/MatAnim
tracks from the v2 anim tables when packed for the mesh, else the
procedural beat/sine envelopes per kind). Speaker cones stay
unpacked (their pump animation is
invisible at backdrop distance). small1's chain-link crowd-barrier
front panels are dropped explicitly (they sit between camera and
band and would wash a translucent fence over the stage); stone's
>3000-span sky/backdrop shells and far terrain/crowd aprons are
dropped by the span/zone rules, with the venue gradient filling
behind the stage. A venue Mesh that fails to parse (arena's
sparks_emitter) is dropped only when its name matches the skip
list; any other parse error still aborts the build.

Generated metadata port/src/mesh_art_meta.blood (committed) holds
MESH_ART_BYTES/MESH_ART_FILE_OFFSET, the counts and buffer offsets,
and per-scene/per-node/per-mesh/per-geometry string tables
(SCENE_IDS/SCENE_STEMS/SCENE_SOURCE_RELS, NODE_IDS, MESH_MAT_NAMES,
MESH_TEX_NAMES, MESH_TEX_QUALIFIED, GEOM_IDS) plus scene node/mesh
ranges. Game.mesh_art in port/src/state.blood must be exactly
MESH_ART_BYTES long; this tool refuses to write metadata that
disagrees with it (same pattern as build_milo_art.py).
"""
import hashlib
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import milo_ps2_decomp
import lamp_scene
import venue_anim
import milo_scene
import milo_anim
import stage_lights
import build_font_art
import build_milo_art
import build_ui_assets as bui

ROOT = bui.ROOT
PORT = bui.PORT
VERSION = 2
HEADER_BYTES = 64
VERTEX_STRIDE = 28
NODE_STRIDE = 132
MESH_STRIDE = 120
GEOM_STRIDE = 24
# v2 appended tables (after the index buffer; header +56/+60 hold
# their section-relative offsets):
#   anim track descriptor (40 bytes) per venue-dynamic mesh with an
#     authored TransAnim/MatAnim track: u32 mesh, u32 sample_count,
#     u32 period_ms, u32 mode (0 clamp / 1 loop / 2 shuttle),
#     u32 sample_off (record index), u32 has_mat, 4*u32 zero pad.
#   anim sample record (64 bytes): f32[12] offset matrix (milo
#     columns X,Y,Z,T; composed(t) * inverse(composed(rest)), so
#     the rest sample is identity) + f32[4] material RGBA.
#   particle descriptor (40 bytes) per venue ParticleSys emitter:
#     u32 scene, i32 texture_id, u32 kind, u32 reserved,
#     f32[3] world position (milo, parent object translation),
#     f32 size_hint, 2*u32 zero pad.
ANIM_TRACK_STRIDE = 40
ANIM_SAMPLE_STRIDE = 64
PARTICLE_STRIDE = 40
ANIM_SAMPLES_PER_TRACK = 12
PARTICLE_MAX_PER_VENUE = 20
MAX_SECTION_BYTES = 5_000_000

# Node kinds (mirror the constants in port/src/mesh_art.blood).
KIND_GROUP = 0
KIND_MESH = 1
KIND_CAM = 2
KIND_TEXT = 3
KIND_BANDLABEL = 4
KIND_BANDBUTTON = 5
KIND_BY_TYPE = {
    'Group': KIND_GROUP,
    'Mesh': KIND_MESH,
    'Cam': KIND_CAM,
    'Text': KIND_TEXT,
    'BandLabel': KIND_BANDLABEL,
    'BandButton': KIND_BANDBUTTON,
}

# Alpha modes.
ALPHA_OPAQUE = 0
ALPHA_TRANSLUCENT = 1
ALPHA_ADDITIVE = 2

# Mesh flags.
MESH_FLAG_REP_INSTANCE = 1
MESH_FLAG_EXTERNAL_TEX = 2
MESH_FLAG_BLACK_MASK = 4
MESH_FLAG_NO_TEXTURE = 8
MESH_FLAG_NO_GEOMETRY = 16
# bit5: venue mesh drawn by the live dynamic pass, not the cached
# static backdrop (see VENUE_DYNAMIC_KINDS below). bits 6..8: kind.
MESH_FLAG_DYNAMIC = 32
MESH_FLAG_DYNAMIC_KIND_SHIFT = 6

NODE_FLAG_WORLD_FALLBACK = 1

# Curated scenes in pack order (scene indices are part of the format;
# track first, then UI in the order requested, then HUD). The builder
# fails loudly if a listed file is missing. `button` and `stars`
# contain no meshes (a Text node each); they are kept so their scene
# indices stay stable for callers that address them by name.
SCENES = [
    ('track', 'track', 'track/gen/track.milo_ps2'),
    ('ui', 'splash', 'ui/gen/splash.milo_ps2'),
    ('ui', 'main', 'ui/gen/main.milo_ps2'),
    ('ui', 'loading', 'ui/gen/loading.milo_ps2'),
    ('ui', 'endgame', 'ui/gen/endgame.milo_ps2'),
    ('ui', 'sel_song', 'ui/gen/sel_song.milo_ps2'),
    ('ui', 'sel_song_quickplay', 'ui/gen/sel_song_quickplay.milo_ps2'),
    ('ui', 'sel_difficulty', 'ui/gen/sel_difficulty.milo_ps2'),
    ('ui', 'career', 'ui/gen/career.milo_ps2'),
    ('ui', 'sel_venue', 'ui/gen/sel_venue.milo_ps2'),
    ('ui', 'button', 'ui/gen/button.milo_ps2'),
    ('ui', 'list_song', 'ui/gen/list_song.milo_ps2'),
    ('ui', 'list_song2', 'ui/gen/list_song2.milo_ps2'),
    ('ui', 'stars', 'ui/gen/stars.milo_ps2'),
    ('ui', 'picture', 'ui/gen/picture.milo_ps2'),
    ('ui', 'picture_venue', 'ui/gen/picture_venue.milo_ps2'),
    ('ui', 'picture_endgame', 'ui/gen/picture_endgame.milo_ps2'),
    ('ui', 'helpbar', 'ui/gen/helpbar.milo_ps2'),
    ('hud', 'hud', 'hud/gen/hud.milo_ps2'),
    ('hud', 'crowd_meter', 'hud/gen/crowd_meter.milo_ps2'),
    ('hud', 'star_meter', 'hud/gen/star_meter.milo_ps2'),
    ('hud', 'score_display', 'hud/gen/score_display.milo_ps2'),
    ('hud', 'streak_display', 'hud/gen/streak_display.milo_ps2'),
    # Original 3D venue stages (world/<venue>/og/gen/<venue>_geom),
    # appended after the HUD scenes so every pre-existing scene index
    # stays stable. Pack order follows songs.VENUE_OF among the
    # originally baked venues (battle 0, small2 2, big 3, theatre 4,
    # fest 5, arena 6 at indices 23..28); small1 (1) and stone (7)
    # follow at 29/30 (their rest-pose geometry needs the tighter
    # front-fence/sky-shell filtering below to frame readably).
    # Meshes are filtered per venue (see VENUE_Y_ZONE /
    # _venue_classify / _venue_dynamic_selection).
    ('world', 'battle', 'world/battle/og/gen/battle_geom.milo_ps2'),
    ('world', 'small2', 'world/small2/og/gen/small2_geom.milo_ps2'),
    ('world', 'big', 'world/big/og/gen/big_geom.milo_ps2'),
    ('world', 'theatre', 'world/theatre/og/gen/theatre_geom.milo_ps2'),
    ('world', 'fest', 'world/fest/og/gen/fest_geom.milo_ps2'),
    ('world', 'arena', 'world/arena/og/gen/arena_geom.milo_ps2'),
    ('world', 'small1', 'world/small1/og/gen/small1_geom.milo_ps2'),
    ('world', 'stone', 'world/stone/og/gen/stone_geom.milo_ps2'),
    # The venues' lamp cans and effect meshes (tools/lamp_scene.py),
    # drawn by gh.lamps from scene index LAMP_SCENE_START + venue.
    *[('lamps', v, f'world/{v}/og/gen/{v}_lighting.milo_ps2') for v in
      ('battle', 'small1', 'small2', 'big', 'theatre', 'fest', 'arena', 'stone')],
]

VENUE_ORDER = ('battle', 'small1', 'small2', 'big', 'theatre', 'fest', 'arena', 'stone')


# Dynamic venue meshes: animated/FX geometry that the original
# drives with TransAnim/MatAnim/ParticleSys per frame. Instead of
# dropping it (the original curation), a bounded subset is packed
# with MESH_FLAG_DYNAMIC + a kind, and gh.scene_render draws it
# live over the cached static backdrop with a cheap procedural
# transform/alpha envelope per kind (the authored keyframes are
# not evaluated; see docs/mesh_art_format.md). Kinds mirror
# gh.meshart.DYN_KIND_* in port/src/mesh_art.blood.
VENUE_DYN_GENERIC = 1   # TransAnim target: gentle beat bob
VENUE_DYN_LIGHT = 2     # glow/flare/lens/beam/searchlight: pulse + sway
VENUE_DYN_FLAME = 3     # flame/fire planes: alpha flicker
VENUE_DYN_CROWD = 4     # crowd/bleacher planes: beat bob
VENUE_DYN_SMOKE = 5     # smoke/fog/haze/dust/dry-ice: drift + pulse
VENUE_DYN_PROP = 6      # ufo/mushroom/tentacle/squid: slow sway
VENUE_DYNAMIC_MAX_FACES = 800
VENUE_DYNAMIC_BUDGET_FACES = 3500
VENUE_DYNAMIC_BUDGET_MESHES = 64
# Selection priority (crowd/flames first, generic TransAnim last).
VENUE_DYNAMIC_PRIORITY = (
    VENUE_DYN_CROWD, VENUE_DYN_FLAME, VENUE_DYN_SMOKE,
    VENUE_DYN_LIGHT, VENUE_DYN_PROP, VENUE_DYN_GENERIC,
)

# Venue visibility states, stored as mesh flag bits (mirrored by
# gh.scene_render.venue_mesh_visible): the mesh is hidden at that
# excitement band; FX means a venue_effect trigger shows it.
MESH_FLAG_HIDE_BAD = 1 << 9
MESH_FLAG_HIDE_OKAY = 1 << 10
MESH_FLAG_HIDE_GREAT = 1 << 11
MESH_FLAG_FX_SHOWS = 1 << 12
# The Mat alpha-tests its texture (small1's chain-link fence).
MESH_FLAG_ALPHA_CUT = 1 << 13
# Not prelit: the material's colour counts, the vertex colours do not.
# (Prelit is the reverse: vertex colours, stored material colour white.)
MESH_FLAG_MAT_COLOR = 1 << 14
# Bits 16..21: 1 + slot of the Environ that lights the mesh, 0 = unlit
# (stage_lights.env_slots, gh.lighting.env).
MESH_ENV_SHIFT = 16
VENUE_HIDE_ALL = MESH_FLAG_HIDE_BAD | MESH_FLAG_HIDE_OKAY | MESH_FLAG_HIDE_GREAT
# Meshes that only place things (crowd floor outline), never drawn.
VENUE_PLACEHOLDERS = ('crowd_area',)


def _venue_state_masks(scene, lighting, objects):
    """{object name: flag bits} from the authored Draw `showing` bytes
    and EventTrigger show/hide lists, for every Mesh, Group and
    ParticleSys under its Group chain."""
    own = {}
    parent = {}
    for o in objects:
        if o['type'] in ('Mesh', 'Group'):
            own[o['name']] = milo_scene.draw_showing(scene, o) is not False
        if o['type'] == 'Group':
            for child in o.get('children') or []:
                parent.setdefault(child, o['name'])
    triggers = []
    for src in (scene, lighting):
        for o in src['objects']:
            if o['type'] == 'EventTrigger':
                triggers.append(milo_scene.parse_eventtrigger(src, o))

    def apply(state, events):
        state = dict(state)
        for event in events:
            for t in triggers:
                if t['event'] != event:
                    continue
                for name in t['show']:
                    state[name] = True
                for name in t['hide']:
                    state[name] = False
        return state

    base = ['start', 'intro_start', 'intro_end', 'excitement_okay']
    states = (
        (MESH_FLAG_HIDE_BAD, apply(own, base + ['excitement_bad'])),
        (MESH_FLAG_HIDE_OKAY, apply(own, base)),
        (MESH_FLAG_HIDE_GREAT, apply(own, base + ['excitement_great'])),
    )
    fx = apply(own, base + ['venue_effect', 'peak_on'])

    def visible(state, name):
        seen = set()
        while name and name not in seen:
            seen.add(name)
            if not state.get(name, True):
                return False
            name = parent.get(name)
        return True

    masks = {}
    for o in objects:
        if o['type'] not in ('Mesh', 'Group', 'ParticleSys'):
            continue
        name = o['name']
        if o['type'] == 'ParticleSys' and name not in parent:
            name = o.get('parent') or name
        bits = 0
        for bit, state in states:
            if not visible(state, name):
                bits |= bit
        if bits and visible(fx, name) and not visible(states[1][1], name):
            bits |= MESH_FLAG_FX_SHOWS
        masks[o['name']] = bits
    return masks


def _mask_never_visible(bits):
    return (bits & VENUE_HIDE_ALL) == VENUE_HIDE_ALL and not bits & MESH_FLAG_FX_SHOWS


# Geometry bytes (vertices and indices, shared geometry once) each
# venue may add to the pool; Game.mesh_art has a hard size limit.
VENUE_GEOM_BUDGET = 350000
VENUE_STAGE_RADIUS = 800.0


def _venue_geometry_selection(mesh_objs, meshes_by_name, world_by_name, masks):
    """Names of the venue meshes to pack, best screen area per byte
    first. Screen area is estimated as world surface area falling off
    with distance from the stage origin, so floors, walls, skies and
    stage dressing win over small high-polygon detail."""
    groups = {}
    for toc, o in enumerate(mesh_objs):
        name = o['name']
        if (_mask_never_visible(masks.get(name, 0))
                or name.startswith(VENUE_PLACEHOLDERS)):
            continue
        verts, indices, _rep = _resolve_geom_source(o, meshes_by_name)
        if len(verts) < 3 or len(indices) < 3:
            continue
        world = world_by_name.get(name)
        if world is None:
            continue
        pts = [_apply_cols(world, (v[0], v[1], v[2])) for v in verts]
        area = 0.0
        for i in range(0, len(indices) - 2, 3):
            a, b, c = (pts[indices[i + k]] for k in range(3))
            u = [b[k] - a[k] for k in range(3)]
            w = [c[k] - a[k] for k in range(3)]
            area += 0.5 * sum(x * x for x in (
                u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2],
                u[0] * w[1] - u[1] * w[0])) ** 0.5
        centre = [sum(p[k] for p in pts) / len(pts) for k in range(3)]
        dist = sum(c * c for c in centre) ** 0.5
        key = (len(verts), len(indices), str(verts[0]), str(verts[-1]))
        group = groups.setdefault(key, [0.0, 0, len(verts) * 28 + len(indices) * 2, toc, []])
        group[0] += area / (1.0 + (dist / VENUE_STAGE_RADIUS) ** 2)
        group[1] += len(indices) // 3
        group[4].append(name)
    kept = set()
    used = 0
    for score, _faces, size, _toc, names in sorted(
            groups.values(), key=lambda g: (-g[0] / g[2], g[3])):
        if used + size <= VENUE_GEOM_BUDGET:
            used += size
            kept.update(names)
    return kept


class _VenueEnvs:
    """Which Environ lights each venue mesh: the one of its nearest Group."""

    def __init__(self, venue, objects):
        self.slots = {n: i for i, n in enumerate(stage_lights.env_slots(venue))}
        self.group_env = {}
        self.parent = {}
        for o in objects:
            if o['type'] == 'Group':
                if o.get('env') in self.slots:
                    self.group_env[o['name']] = o['env']
                for child in o.get('children') or []:
                    self.parent.setdefault(child, o['name'])

    def slot_of(self, name):
        seen = set()
        while name and name not in seen:
            seen.add(name)
            if name in self.group_env:
                return self.slots[self.group_env[name]]
            name = self.parent.get(name)
        return self.slots['stage.env']

# Meshes whose parse failure is tolerated (arena sparks_emitter).
VENUE_SKIP_NAME_SUBSTRINGS = ('spark', 'flame', 'smoke', 'particle')


def _venue_name_skipped(name):
    low = (name or '').lower()
    return any(s in low for s in VENUE_SKIP_NAME_SUBSTRINGS)


def _venue_dynamic_kind(name, trans_targets):
    """VENUE_DYN_* kind for a mesh name (0 = not dynamic)."""
    low = (name or '').lower()
    if 'speaker_cone' in low:
        # Cone pumps are invisible at backdrop distance and the
        # authored anims target whole amp groups, not cones alone;
        # amp cabinets keep their baked cone textures instead.
        return 0
    if 'crowd_area' in low:
        return 0  # a floor plane, not a crowd
    if 'bleacher' in low and 'folk' not in low:
        return 0  # bleacher structure (battle's spans cross the
        # camera plane); bleacher_folk figure planes stay dynamic
    if low.startswith('smoke_plane') or 'smoke_field' in low:
        return 0  # backdrop haze plane behind the stage; drawn
        # depth-less in the live pass it would wash the centre out
    if 'crwd' in low or 'crowd' in low or 'bleacher' in low or 'folk' in low:
        return VENUE_DYN_CROWD
    if 'flame' in low or 'fire' in low:
        return VENUE_DYN_FLAME
    if ('smoke' in low or 'fog' in low or 'haze' in low or 'dust' in low
            or 'dry_ice' in low):
        return VENUE_DYN_SMOKE
    if ('searchlight' in low or 'glow' in low or 'flare' in low
            or 'lens' in low or 'beam' in low or 'spark' in low
            or '_spot' in low or 'spot_' in low):
        return VENUE_DYN_LIGHT
    if 'mushroom' in low or 'tentacle' in low or 'squid' in low or 'ufo' in low:
        return VENUE_DYN_PROP
    if name in trans_targets:
        return VENUE_DYN_GENERIC
    return 0


def _venue_world_bounds(verts, world_cols):
    """(lo, hi) world bounds of resolved verts, or (None, None)."""
    if not world_cols or _is_zero_matrix(world_cols):
        return None, None
    pts = [_apply_cols(world_cols, (float(v[0]), float(v[1]), float(v[2])))
           for v in verts]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    return lo, hi


def _venue_trans_targets(objects):
    """TransAnim target names (mesh or Group), expanded through
    Group child lists so group-driven meshes count as animated."""
    groups = {o['name']: (o.get('children') or [])
              for o in objects if o['type'] == 'Group'}
    targets = set()

    def expand(name, seen):
        if name in seen:
            return
        seen.add(name)
        targets.add(name)
        for child in groups.get(name, []):
            expand(child, seen)

    for o in objects:
        if o['type'] == 'TransAnim' and o.get('target'):
            expand(o['target'], set())
    return targets


def _venue_dynamic_selection(objects, meshes_by_name, nodes_world_by_name,
                             masks):
    """{mesh_name: dyn_kind} for the venue's dynamic subset.

    Candidates pass the dynamic geometry rules (see the VENUE_DYN_*
    constants; crowd planes may reach into the audience zone), then
    a deterministic budget (priority kind, then TOC order) picks
    at most VENUE_DYNAMIC_BUDGET_MESHES meshes /
    VENUE_DYNAMIC_BUDGET_FACES faces drawn live per frame.
    """
    targets = _venue_trans_targets(objects)
    candidates = []   # (priority_index, toc_index, kind, name, faces)
    for toc_index, o in enumerate(objects):
        if o['type'] != 'Mesh':
            continue
        name = o['name']
        if _mask_never_visible(masks.get(name, 0)):
            continue
        kind = _venue_dynamic_kind(name, targets)
        # Distant crowd planes and bleachers stay in the depth-sorted
        # static pass.
        if kind in (0, VENUE_DYN_CROWD):
            continue
        verts, indices, _is_rep = _resolve_geom_source(o, meshes_by_name)
        faces = len(indices) // 3
        if len(verts) < 3 or faces > VENUE_DYNAMIC_MAX_FACES:
            continue
        if _venue_world_bounds(verts, nodes_world_by_name.get(name))[0] is None:
            continue
        candidates.append((VENUE_DYNAMIC_PRIORITY.index(kind),
                           toc_index, kind, name, faces))
    candidates.sort()
    selected = {}
    total_faces = 0
    for _prio, _toc, kind, name, faces in candidates:
        if len(selected) >= VENUE_DYNAMIC_BUDGET_MESHES:
            break
        if total_faces + faces > VENUE_DYNAMIC_BUDGET_FACES:
            continue
        selected[name] = kind
        total_faces += faces
    return selected


def _parse_const(path, name):
    m = re.search(rf'pub const {name}: u\w+ = (\d+)', open(path).read())
    if not m:
        raise RuntimeError(f'missing {name} in {path}')
    return int(m.group(1))


def _parse_str_array(path, name):
    text = open(path).read()
    m = re.search(rf'{name}[^=]*=\s*\[(.*?)\n\]', text, re.S)
    if not m:
        raise RuntimeError(f'missing {name} in {path}')
    return re.findall(r'"([^"]*)"', m.group(1))


def _parse_u32_array(path, name):
    text = open(path).read()
    m = re.search(rf'{name}[^=]*=\s*\[(.*?)\n\]', text, re.S)
    if not m:
        raise RuntimeError(f'missing {name} in {path}')
    return [int(v) for v in re.findall(r'(\d+)u32', m.group(1))]


def miloart_id_map():
    """qualified milo_art id -> canonical TEX_IDS index (aliases resolved)."""
    path = os.path.join(PORT, 'src/milo_art_meta.blood')
    if not os.path.isfile(path):
        raise RuntimeError('milo_art_meta.blood missing; run '
                           'tools/build_visual_assets.py first')
    tex_ids = _parse_str_array(path, 'TEX_IDS')
    alias_ids = _parse_str_array(path, 'ALIAS_IDS')
    alias_idx = _parse_u32_array(path, 'ALIAS_INDEX')
    if len(alias_ids) != len(alias_idx):
        raise RuntimeError('milo_art_meta ALIAS_IDS/ALIAS_INDEX mismatch')
    mapping = {t: i for i, t in enumerate(tex_ids)}
    for aid, idx in zip(alias_ids, alias_idx):
        mapping[aid] = idx
    return mapping


def _matrix_cols(transform, which):
    """Flat 12-float column list (X,Y,Z,T) for 'local'/'world', or None."""
    if not transform:
        return None
    cols = (transform.get(which) or {}).get('columns')
    if not cols or len(cols) != 4:
        return None
    return [float(c) for col in cols for c in col]


def _is_zero_matrix(cols):
    return cols is not None and all(v == 0.0 for v in cols)


def _apply_cols(cols, v):
    return tuple(sum(cols[c * 3 + r] * v[c] for c in range(3)) + cols[9 + r]
                 for r in range(3))


def _quant_vertex(v):
    """12-float source vertex -> stored 28-byte vertex record."""
    pos = v[0:3]
    nrm = []
    for c in v[3:6]:
        c = max(-1.0, min(1.0, float(c)))
        nrm.append(int(round(c * 127.0)))
    nrm.append(0)
    col = []
    for c in v[6:10]:
        c = max(0.0, min(1.0, float(c)))
        col.append(int(round(c * 255.0)))
    return (struct.pack('<3f', *[float(x) for x in pos])
            + struct.pack('<4b', *nrm)
            + struct.pack('<4B', *col)
            + struct.pack('<2f', float(v[10]), float(v[11])))


def _tex_stats(scene, tex_obj, cache, scene_idx):
    """(has_translucent_pixel, is_black_mask) for an embedded Tex, or None.

    Decodes the embedded texture once per (scene, tex name). Returns
    None for reference-only/external textures.
    """
    if tex_obj is None or not tex_obj.get('embedded'):
        return None
    key = (scene_idx, tex_obj.get('name', ''))
    if key in cache:
        return cache[key]
    rec = scene.get('_tex_by_off', {}).get(tex_obj.get('stream_offset'))
    result = None
    if rec is not None:
        try:
            w, h, rgba = milo_ps2_decomp.decode_texture(scene['_stream'], rec)
        except Exception:
            w, h, rgba = 0, 0, b''
        if w > 0 and h > 0 and len(rgba) == w * h * 4:
            has_alpha = False
            opaque = 0
            all_black = True
            for i in range(w * h):
                a = rgba[i * 4 + 3]
                if a < 250:
                    has_alpha = True
                if a > 40:
                    opaque += 1
                    if rgba[i * 4] >= 8 or rgba[i * 4 + 1] >= 8 or rgba[i * 4 + 2] >= 8:
                        all_black = False
            result = (has_alpha, opaque > 0 and all_black)
    cache[key] = result
    return result


def _resolve_geom_source(mesh, meshes_by_name):
    """(verts, indices, is_rep) for a Mesh object, following rep chains."""
    verts = mesh.get('_verts') or []
    if verts:
        return verts, mesh.get('_indices_full') or mesh.get('indices') or [], False
    seen = {mesh.get('name')}
    rep_name = mesh.get('rep_name') or ''
    while rep_name and rep_name not in seen:
        seen.add(rep_name)
        rep = meshes_by_name.get(rep_name)
        if rep is None:
            break
        rverts = rep.get('_verts') or []
        if rverts:
            return (rverts,
                    rep.get('_indices_full') or rep.get('indices') or [], True)
        rep_name = rep.get('rep_name') or ''
    return [], [], False


# ------------------------------------------------- venue anim tracks
#
# Authored venue animation (v2): TransAnim keys are absolute local
# poses of their target (proven against rest locals, see
# docs/milo_animation_format.md). For each packed dynamic mesh we
# bake the world-pose OFFSET track of its best anim: sample the
# parent chain with the animated node's local replaced by the
# evaluated key pose (other locals at rest), compose root->mesh,
# and store composed(t) * inverse(composed(rest)) per sample, so
# the runtime applies offset(t) * saved_world and the rest pose is
# reproduced exactly even where saved worlds do not compose.


def _cols_compose(a, b):
    """a o b for flat 12-float [X,Y,Z,T] column matrices."""
    out = [0.0] * 12
    for c in range(3):
        for r in range(3):
            out[c * 3 + r] = sum(a[k * 3 + r] * b[c * 3 + k] for k in range(3))
    for r in range(3):
        out[9 + r] = sum(a[k * 3 + r] * b[9 + k] for k in range(3)) + a[9 + r]
    return out


def _cols_inverse(m):
    """Inverse of a flat 12-float affine [X,Y,Z,T] matrix."""
    # rows of the 3x3 part: R[r][c] = m[c*3+r]
    r = [[m[c * 3 + row] for c in range(3)] for row in range(3)]
    det = (r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1])
           - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
           + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0]))
    if abs(det) < 1e-12:
        return None
    inv = [[0.0] * 3 for _ in range(3)]
    cof = [[0.0] * 3 for _ in range(3)]
    for i in range(3):
        for j in range(3):
            rows = [x for x in range(3) if x != i]
            cols_ = [x for x in range(3) if x != j]
            minor = (r[rows[0]][cols_[0]] * r[rows[1]][cols_[1]]
                     - r[rows[0]][cols_[1]] * r[rows[1]][cols_[0]])
            cof[i][j] = minor if (i + j) % 2 == 0 else -minor
    for i in range(3):
        for j in range(3):
            inv[i][j] = cof[j][i] / det
    t = [m[9], m[10], m[11]]
    it = [-sum(inv[row][k] * t[k] for k in range(3)) for row in range(3)]
    out = [0.0] * 12
    for c in range(3):
        for row in range(3):
            out[c * 3 + row] = inv[row][c]
    out[9], out[10], out[11] = it
    return out


def _anim_filter_rank(name):
    low = (name or '').lower()
    if 'okay' in low:
        return 0
    if 'great' in low:
        return 2
    if 'off' in low or 'reset' in low or 'rewind' in low or 'skip' in low:
        return 9
    return 3


def _venue_anim_candidates(objects, mesh_name, parent_of):
    """[(rank, anim_obj, filter_obj_or_None)] for a dynamic mesh:
    TransAnims targeting the mesh itself (rank base) or an ancestor
    Group (+10), each with its preferred AnimFilter when one targets
    the anim by name. Filters with a non-forward range (end <=
    start, the engine's 'off/reset' states) are deprioritised by
    _anim_filter_rank via their names and skipped when a forward
    filter exists."""
    chain = []
    n = mesh_name
    seen = set()
    while n and n not in seen:
        seen.add(n)
        chain.append(n)
        n = parent_of.get(n)
    chain_set = set(chain)
    filts_by_anim = {}
    for o in objects:
        if o['type'] == 'AnimFilter' and o.get('target_anim'):
            filts_by_anim.setdefault(o['target_anim'], []).append(o)
    out = []
    for o in objects:
        if o['type'] != 'TransAnim':
            continue
        tgt = o.get('target') or ''
        if not tgt or tgt not in chain_set:
            continue
        direct = 0 if tgt == mesh_name else 10
        filts = filts_by_anim.get(o['name']) or []
        live = [f for f in filts
                if float(f.get('end') or 0) > float(f.get('start') or 0)]
        pool = live or filts
        if pool:
            best = min(pool, key=lambda f: _anim_filter_rank(f['name']))
            out.append((direct + _anim_filter_rank(best['name']),
                        o, best))
        else:
            out.append((direct + 1, o, None))
    out.sort(key=lambda t: t[0])
    return out


def _venue_matanim_candidate(objects, mat_name):
    """Best (matanim, filter) for a material, or (None, None)."""
    if not mat_name:
        return None, None
    filts_by_anim = {}
    for o in objects:
        if o['type'] == 'AnimFilter' and o.get('target_anim'):
            filts_by_anim.setdefault(o['target_anim'], []).append(o)
    cands = []
    for idx, o in enumerate(objects):
        if o['type'] != 'MatAnim' or (o.get('target') or '') != mat_name:
            continue
        filts = filts_by_anim.get(o['name']) or []
        live = [f for f in filts
                if float(f.get('end') or 0) > float(f.get('start') or 0)]
        pool = live or filts
        if pool:
            best = min(pool, key=lambda f: _anim_filter_rank(f['name']))
            cands.append((_anim_filter_rank(best['name']), idx, o, best))
        else:
            cands.append((1, idx, o, None))
    if not cands:
        return None, None
    cands.sort()
    return cands[0][2], cands[0][3]


def _anim_frame_range(anim, filt):
    times = [k[-1] for k in (anim.get('rot_keys') or [])
             + (anim.get('trans_keys') or []) + (anim.get('scale_keys') or [])]
    lo = min(times) if times else 0.0
    hi = max(times) if times else 0.0
    if filt is not None:
        start = float(filt.get('start') or 0.0)
        end = float(filt.get('end') or 0.0)
        if end > 1e6:
            end = hi
        if end <= start:
            return start, hi if hi > start else start + 1.0
        return start, end
    if hi <= lo:
        hi = lo + 1.0
    return lo, hi


def _local_from_anim(obj, anim, frame):
    """Local [X,Y,Z,T] cols of obj at anim frame (rest fallback)."""
    cols = _matrix_cols(obj.get('transform'), 'local')
    if cols is None:
        cols = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0]
    if anim is None:
        return cols
    pose = milo_anim.eval_transanim(anim, frame)
    rest_cols = [cols[i * 3:(i + 1) * 3] for i in range(4)]
    pos = pose['pos'] if pose['pos'] is not None else rest_cols[3]
    quat = (pose['quat'] if pose['quat'] is not None
            else milo_anim._cols_to_quat(rest_cols))
    if pose['scale'] is not None:
        scale = pose['scale']
    else:
        scale = [(sum(x * x for x in rest_cols[c])) ** 0.5 or 1.0
                 for c in range(3)]
    composed = milo_anim._compose_cols(
        [float(x) for x in pos], quat, [float(x) for x in scale])
    return [float(x) for col in composed for x in col]


def _venue_track_samples(objects, obj_by_name, parent_of, mesh_name,
                         mesh_rec):
    """(period_ms, mode, samples) for one dynamic mesh, or None when
    no authored TransAnim/MatAnim covers it. samples is a list of
    (offset_cols12, rgba4)."""
    cands = _venue_anim_candidates(objects, mesh_name, parent_of)
    mat_anim, mat_filt = _venue_matanim_candidate(
        objects, mesh_rec.get('mat_name') or '')
    if not cands and mat_anim is None:
        return None
    anim = filt = None
    period_ms, mode = 1000, 1
    start = end = 0.0
    mat_start = mat_end = 0.0
    if cands:
        _rank, anim, filt = cands[0]
        start, end = _anim_frame_range(anim, filt)
        mode = int((filt or anim).get('hdr_c') or 0)
        if mode not in (0, 1, 2):
            mode = 1
        if mode == 0 and filt is None:
            # Unfiltered venue anims are ambient loops in the
            # engine (group/filter frame wrapping); one-shot
            # hit/pump anims carry explicit filters. Loop them.
            mode = 1
        period_ms = int(round((end - start) * 1000.0 / 30.0))
        period_ms = max(250, min(30000, period_ms))
    if mat_anim is not None:
        mat_start, mat_end = _anim_frame_range(mat_anim, mat_filt)
        if not cands:
            period_ms = int(round((mat_end - mat_start) * 1000.0 / 30.0))
            period_ms = max(250, min(30000, period_ms))
            mode = int((mat_filt or mat_anim).get('hdr_c') or 0)
            if mode not in (0, 1, 2):
                mode = 1
    # parent chain root..mesh
    chain = []
    n = mesh_name
    seen = set()
    while n and n not in seen and n in obj_by_name:
        seen.add(n)
        chain.append(n)
        n = parent_of.get(n)
    chain = chain[::-1]
    tgt_name = (anim.get('target') or '') if anim else None

    def composed(frame):
        world = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0]
        for nm in chain:
            obj = obj_by_name[nm]
            use = anim if (anim is not None and nm == tgt_name) else None
            lf = frame if use is not None else 0.0
            world = _cols_compose(world, _local_from_anim(obj, use, lf))
        return world

    rest_inv_source = composed(start)
    rest_inv = _cols_inverse(rest_inv_source)
    samples = []
    n_samp = ANIM_SAMPLES_PER_TRACK
    for i in range(n_samp):
        frac = i / (n_samp - 1) if n_samp > 1 else 0.0
        if anim is not None:
            frame = start + (end - start) * frac
            world = composed(frame)
            if rest_inv is None:
                offset = world
            else:
                offset = _cols_compose(world, rest_inv)
        else:
            offset = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0]
        rgba = list(mesh_rec.get('mat_color') or [1.0, 1.0, 1.0, 1.0])
        if mat_anim is not None:
            mframe = mat_start + (mat_end - mat_start) * frac
            ev = milo_anim.eval_matanim(mat_anim, mframe)
            if ev.get('color'):
                rgba = [float(x) for x in ev['color'][:4]]
                while len(rgba) < 4:
                    rgba.append(1.0)
            if ev.get('alpha'):
                rgba[3] = float(ev['alpha'][0])
        samples.append((offset, rgba))
    # Guards: authored paths that fly the mesh thousands of units
    # off-stage (the stone UFO exit keys) and identity-only tracks
    # with no material variation are dropped -- the runtime keeps
    # its procedural envelopes for those meshes.
    max_trans = 0.0
    identity = True
    ident = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0]
    for offset, _rgba in samples:
        d = (offset[9] ** 2 + offset[10] ** 2 + offset[11] ** 2) ** 0.5
        max_trans = max(max_trans, d)
        if any(abs(offset[i] - ident[i]) > 1e-9 for i in range(12)):
            identity = False
    if max_trans > 1200.0:
        return None
    mat_varies = any(s[1] != samples[0][1] for s in samples)
    if identity and not mat_varies:
        return None
    if identity and mat_anim is not None and mat_varies:
        # colour-only track: follow the MatAnim's own period/mode
        period_ms = int(round((mat_end - mat_start) * 1000.0 / 30.0))
        period_ms = max(250, min(30000, period_ms))
        mode = int((mat_filt or mat_anim).get('hdr_c') or 0)
        if mode not in (0, 1, 2):
            mode = 1
    return period_ms, mode, samples


PARTICLE_KIND_BY_NAME = (
    (('flame', 'fire'), 0),
    (('smoke', 'fog', 'haze', 'dust'), 1),
    (('spark',), 2),
    (('glow', 'flare', 'lens'), 4),
)


def _particle_kind(name):
    low = (name or '').lower()
    for keys, kind in PARTICLE_KIND_BY_NAME:
        if any(k in low for k in keys):
            return kind
    return 5


def _venue_particles(scene, objects, obj_by_name, node_world_by_name,
                     tex_id_map, category, stem, scene_idx, masks):
    """ParticleSys emitters as (scene, tex_id, kind, [x,y,z]) dicts.

    The ParticleSys bodies are not decoded (see docs); the emitter
    parent (first .grp/.mesh string), material (first .mat string)
    and world position (parent node's saved world translation) are
    taken from the scene graph, which is what the runtime needs to
    place deterministic billboard puffs at the authored spots."""
    mats = {o['name']: o for o in objects if o['type'] == 'Mat'}
    out = []
    for o in objects:
        if o['type'] != 'ParticleSys':
            continue
        # trackfx's parser now decodes the ParticleSys body directly
        # (parent/mat strings); keep the old string-scan fallback for
        # any undecoded object variant.
        strs = o.get('strings') or []
        parent = o.get('parent') or next((s for s in strs
                       if s.endswith('.grp') or s.endswith('.mesh')), None)
        mat_name = o.get('mat') or next((s for s in strs if s.endswith('.mat')), None)
        if parent is None or parent not in node_world_by_name:
            continue
        if _mask_never_visible(masks.get(o['name'], 0)):
            continue
        tex_id = -1
        mat = mats.get(mat_name or '')
        if mat is not None and mat.get('texture'):
            qual = build_milo_art._qualified_id(
                category, stem, mat['texture'])
            tex_id = tex_id_map.get(qual, -1)
            if tex_id < 0 and o.get('filename'):
                pass
        wc = node_world_by_name[parent]
        out.append({
            'scene': scene_idx,
            'texture_id': tex_id,
            'kind': _particle_kind(o['name']),
            'pos': [float(wc[9]), float(wc[10]), float(wc[11])],
            'name': o['name'],
            'state': masks.get(o['name'], 0),
        })
        if len(out) >= PARTICLE_MAX_PER_VENUE:
            break
    return out


def collect(expanded, tex_id_map):
    """Parse the curated scenes; returns the packed tables + counters."""
    scenes_meta = []   # per-scene dicts for mesh_art_meta.blood
    nodes = []         # binary node records (dicts until packed)
    meshes = []        # binary mesh instance records
    geoms = []         # geometry pool entries
    anim_tracks = []   # v2: {mesh, period_ms, mode, has_mat, samples}
    particles = []     # v2: ParticleSys emitter records
    geom_by_hash = {}
    vertex_buf = bytearray()
    index_buf = bytearray()
    tex_stats_cache = {}
    unmapped_tex = {}  # (scene_id, mat, tex_name, qualified) -> mesh count
    stats = {
        'scenes': 0, 'nodes': 0, 'meshes': 0, 'geoms': 0,
        'source_verts': 0, 'source_faces': 0, 'rep_instances': 0,
        'no_geometry': 0, 'parse_errors': 0, 'tex_mapped': 0,
        'tex_unmapped_meshes': 0, 'external_tex_meshes': 0,
        'world_fallback_nodes': 0, 'venue_skipped_meshes': 0,
        'venue_dynamic_meshes': 0,
    }

    for scene_idx, (category, stem, rel) in enumerate(SCENES):
        path = os.path.join(expanded, *rel.split('/'))
        if not os.path.isfile(path):
            raise RuntimeError(f'curated mesh scene missing: {path}')
        scene = milo_scene.parse_scene(path)
        scene_id = f'{SCENES[scene_idx][0]}/{stem}'
        objects = scene['objects']
        lamps = category == 'lamps'
        venue = stem if category == 'world' or lamps else None
        if lamps:
            category = 'world'  # texture ids
        lighting = None
        if venue:
            lighting = milo_scene.parse_scene(os.path.join(
                expanded, 'world', venue, 'og', 'gen', venue + '_lighting.milo_ps2'))
        errors = [o for o in objects if 'parse_error' in o]
        if errors:
            stats['parse_errors'] += len(errors)
            # Venue scenes may drop parse failures on meshes the
            # venue filter would skip anyway (arena sparks_emitter);
            # anything else still aborts the build loudly.
            tolerated = venue is not None and all(
                o['type'] == 'Mesh' and _venue_name_skipped(o['name'])
                for o in errors)
            if not tolerated:
                raise RuntimeError(
                    f'{rel}: {len(errors)} object(s) failed to parse: '
                    + '; '.join(f"{o['name']}: {o['parse_error']}"
                                for o in errors))
            objects = [o for o in objects if 'parse_error' not in o]
        mats = {o['name']: o for o in objects if o['type'] == 'Mat'}
        tex_by_name = {o['name']: o for o in objects if o['type'] == 'Tex'}
        mesh_objs = [o for o in objects if o['type'] == 'Mesh']
        meshes_by_name = {o['name']: o for o in mesh_objs}
        if lamps:
            keep = set(lamp_scene.selected_meshes(venue))
            mesh_objs = [o for o in mesh_objs if o['name'] in keep]
            # Some can materials live in the venue's geometry scene.
            geom = milo_scene.parse_scene(os.path.join(
                expanded, f'world/{venue}/og/gen/{venue}_geom.milo_ps2'))
            for shared in geom['objects']:
                if shared['type'] == 'Mat' and shared['name'] not in mats:
                    mats[shared['name']] = dict(shared, _scene=geom)
                elif shared['type'] == 'Tex':
                    tex_by_name.setdefault(shared['name'], shared)
        for o in mesh_objs:
            stats['source_verts'] += o.get('vertex_count', 0)
            stats['source_faces'] += o.get('face_count', 0)

        # Node table for this scene, in TOC order.
        scene_node_start = len(nodes)
        node_index_by_name = {}
        for o in objects:
            if o['type'] not in KIND_BY_TYPE or lamps and (
                    o['type'] != 'Mesh' or o['name'] not in keep):
                continue
            transform = o.get('transform')
            local_cols = _matrix_cols(transform, 'local') or [0.0] * 12
            world_cols = _matrix_cols(transform, 'world') or [0.0] * 12
            flags = 0
            if _is_zero_matrix(world_cols) and not _is_zero_matrix(local_cols):
                world_cols = list(local_cols)
                flags |= NODE_FLAG_WORLD_FALLBACK
                stats['world_fallback_nodes'] += 1
            cam = o.get('tail_floats') or []
            cam_near = float(cam[0]) if len(cam) > 0 and o['type'] == 'Cam' else 0.0
            cam_far = float(cam[1]) if len(cam) > 1 and o['type'] == 'Cam' else 0.0
            cam_fov = float(cam[2]) if len(cam) > 2 and o['type'] == 'Cam' else 0.0
            node_index_by_name.setdefault(o['name'], len(nodes))
            nodes.append({
                'kind': KIND_BY_TYPE[o['type']],
                'scene': scene_idx,
                'name': o['name'],
                'parent_name_field': o.get('parent') or '',
                'parent': -1,
                'mesh': -1,
                'flags': flags,
                'draw_order': 0,
                'local': local_cols,
                'world': world_cols,
                'cam': (cam_near, cam_far, cam_fov),
            })

        # Parents: Group child lists are authoritative (first group
        # wins); fall back to the saved parent string.
        parent_of = {}
        for o in objects:
            if o['type'] == 'Group':
                for child in o.get('children') or []:
                    parent_of.setdefault(child, o['name'])
        for node in nodes[scene_node_start:]:
            pname = parent_of.get(node['name']) or node['parent_name_field']
            if pname and pname in node_index_by_name:
                node['parent'] = node_index_by_name[pname]

        # Draw order: DFS through Group child lists (roots first in
        # TOC order), then any unvisited nodes in TOC order. Cycles
        # are cut by the visited set.
        obj_by_name = {o['name']: o for o in objects}
        child_of_any = set()
        for o in objects:
            if o['type'] == 'Group':
                child_of_any.update(o.get('children') or [])
        draw_counter = [0]
        visited = set()

        def dfs(name):
            if name in visited or name not in node_index_by_name:
                return
            visited.add(name)
            node = nodes[node_index_by_name[name]]
            node['draw_order'] = draw_counter[0]
            draw_counter[0] += 1
            obj = obj_by_name.get(name)
            if obj is not None and obj['type'] == 'Group':
                for child in obj.get('children') or []:
                    dfs(child)

        for node in nodes[scene_node_start:]:
            if node['name'] not in child_of_any:
                dfs(node['name'])
        for node in nodes[scene_node_start:]:
            dfs(node['name'])

        # Visibility states, lighting and the budgeted live-drawn
        # subset, picked before the packing loop.
        venue_dyn_selected = {}
        venue_masks = {}
        venue_envs = None
        if venue:
            venue_masks = _venue_state_masks(scene, lighting, objects)
            venue_envs = _VenueEnvs(venue, objects)
            world_by_name = {
                n['name']: n['world']
                for n in nodes[scene_node_start:]}
            if lamps:
                venue_kept = keep
            else:
                venue_dyn_selected = _venue_dynamic_selection(
                    objects, meshes_by_name, world_by_name, venue_masks)
                venue_kept = _venue_geometry_selection(
                    mesh_objs, meshes_by_name, world_by_name, venue_masks)
                # Animated meshes ride on top of the budget.
                venue_kept |= {n for n in venue_anim.meshes(venue, 'geom')
                               if not _mask_never_visible(venue_masks.get(n, 0))}

        # Mesh instances, in TOC order.
        scene_mesh_start = len(meshes)
        for o in mesh_objs:
            node_idx = node_index_by_name[o['name']]
            verts, indices, is_rep = _resolve_geom_source(o, meshes_by_name)
            dyn_kind = 0
            state_bits = 0
            blend = None
            grey = False
            prelit = None
            if (venue or category == 'hud') and mats.get(o.get('material') or ''):
                mat_blend, use_env, prelit, alpha_cut = milo_scene.mat_render_flags(
                    mats[o['material']].get('_scene', scene),
                    mats[o['material']])
                if venue:
                    blend = mat_blend
            if prelit is False:
                state_bits |= MESH_FLAG_MAT_COLOR
            if category == 'track' and o.get('material') in ('gem.mat', 'top.mat', 'star.mat'):
                state_bits |= MESH_FLAG_ALPHA_CUT  # blended, but hides its own shadow
            if venue:
                state_bits |= venue_masks.get(o['name'], 0)
                if o['name'] not in venue_kept:
                    stats['venue_skipped_meshes'] += 1
                    continue
                dyn_kind = venue_dyn_selected.get(o['name'], 0)
                if prelit is None:
                    grey = True
                else:
                    if alpha_cut and blend == 1:
                        state_bits |= MESH_FLAG_ALPHA_CUT
                    if use_env:
                        state_bits |= (venue_envs.slot_of(o['name']) + 1) << MESH_ENV_SHIFT
            flags = state_bits
            if dyn_kind:
                flags |= MESH_FLAG_DYNAMIC
                flags |= dyn_kind << MESH_FLAG_DYNAMIC_KIND_SHIFT
                stats['venue_dynamic_meshes'] += 1
            if is_rep:
                flags |= MESH_FLAG_REP_INSTANCE
                stats['rep_instances'] += 1
            geom_id = -1
            vcount = 0
            icount = 0
            uv_bounds = [0.0, 0.0, 0.0, 0.0]
            local_min = [0.0, 0.0, 0.0]
            local_max = [0.0, 0.0, 0.0]
            if verts:
                vcount = len(verts)
                icount = len(indices)
                if vcount > 65535:
                    raise RuntimeError(
                        f'{rel} {o["name"]}: {vcount} vertices exceeds u16 '
                        'index range')
                if indices and max(indices) >= vcount:
                    raise RuntimeError(
                        f'{rel} {o["name"]}: index {max(indices)} out of '
                        f'range for {vcount} vertices')
                vbytes = b''.join(_quant_vertex(v) for v in verts)
                ibytes = struct.pack(f'<{len(indices)}H', *indices) if indices else b''
                digest = hashlib.sha256(vbytes + ibytes).digest()
                entry = geom_by_hash.get(digest)
                if entry is None:
                    entry = {
                        'id': len(geoms),
                        'vertex_start': len(vertex_buf) // VERTEX_STRIDE,
                        'vertex_count': vcount,
                        'index_start': len(index_buf) // 2,
                        'index_count': icount,
                        'public_id': f'{scene_id}:{o["name"]}',
                    }
                    vertex_buf += vbytes
                    index_buf += ibytes
                    geom_by_hash[digest] = entry
                    geoms.append(entry)
                geom_id = entry['id']
                us = [(float(v[10]), float(v[11])) for v in verts]
                uv_bounds = [min(u[0] for u in us), min(u[1] for u in us),
                             max(u[0] for u in us), max(u[1] for u in us)]
                pts = [(float(v[0]), float(v[1]), float(v[2])) for v in verts]
                local_min = [min(p[i] for p in pts) for i in range(3)]
                local_max = [max(p[i] for p in pts) for i in range(3)]
            else:
                flags |= MESH_FLAG_NO_GEOMETRY
                stats['no_geometry'] += 1

            mat = mats.get(o.get('material') or '')
            mat_color = [1.0, 1.0, 1.0, 1.0]
            uv_scale = [1.0, 1.0]
            tex_name = ''
            tex_id = -1
            qualified = ''
            alpha_mode = ALPHA_OPAQUE
            if mat is not None:
                ca = mat.get('color_a_f32_17_32') or [1.0, 1.0, 1.0, 1.0]
                mat_color = [float(ca[i]) if i < len(ca) else 1.0 for i in range(4)]
                us = mat.get('uv_scale_inferred') or [1.0, 1.0]
                uv_scale = [float(us[0]), float(us[1])]
                tex_name = mat.get('texture') or ''
            if grey:
                # No material: unlit grey rather than a white slab.
                mat_color = [0.3, 0.3, 0.3, 1.0]
            elif prelit:
                mat_color[:3] = [1.0, 1.0, 1.0]
            if not tex_name:
                flags |= MESH_FLAG_NO_TEXTURE
                if mat_color[3] < 0.999:
                    alpha_mode = ALPHA_TRANSLUCENT
            else:
                tex_obj = tex_by_name.get(tex_name)
                qualified = build_milo_art._qualified_id(category, stem, tex_name)
                tex_id = tex_id_map.get(qualified, -1)
                if tex_id < 0 and tex_obj is not None and tex_obj.get('filename'):
                    alt = build_milo_art._qualified_id(
                        category, stem, tex_obj['filename'])
                    if alt in tex_id_map:
                        qualified = alt
                        tex_id = tex_id_map[alt]
                if tex_id < 0 and venue and tex_obj is not None and tex_obj.get('filename'):
                    alt = build_milo_art._qualified_id('anim', venue, tex_obj['filename'])
                    if alt in tex_id_map:
                        qualified = alt
                        tex_id = tex_id_map[alt]
                if tex_id >= 0:
                    stats['tex_mapped'] += 1
                else:
                    stats['tex_unmapped_meshes'] += 1
                    flags |= MESH_FLAG_EXTERNAL_TEX
                    if tex_obj is None or not tex_obj.get('embedded'):
                        stats['external_tex_meshes'] += 1
                    key = (scene_id, o.get('material') or '', tex_name, qualified)
                    unmapped_tex[key] = unmapped_tex.get(key, 0) + 1
                stem_tex = build_milo_art._sanitize(tex_name)
                if '_add' in stem_tex:
                    alpha_mode = ALPHA_ADDITIVE
                else:
                    tstats = _tex_stats(scene, tex_obj, tex_stats_cache, scene_idx)
                    if tstats is not None and tstats[0]:
                        alpha_mode = ALPHA_TRANSLUCENT
                    elif mat_color[3] < 0.999:
                        alpha_mode = ALPHA_TRANSLUCENT
                    if (not venue and tstats is not None and tstats[1]
                            and max(mat_color[0], mat_color[1], mat_color[2]) > 0.05):
                        flags |= MESH_FLAG_BLACK_MASK

            if blend in (2, 4):
                alpha_mode = ALPHA_ADDITIVE
                if blend == 2:
                    mat_color[3] = 1.0  # plain add ignores the material alpha
            elif blend == 1:
                alpha_mode = ALPHA_OPAQUE
            elif blend == 3 and alpha_mode == ALPHA_ADDITIVE:
                alpha_mode = ALPHA_TRANSLUCENT

            # World bounds under the node's effective world matrix.
            world_min = [0.0, 0.0, 0.0]
            world_max = [0.0, 0.0, 0.0]
            if verts:
                wcols = nodes[node_idx]['world']
                wpts = [_apply_cols(wcols, (float(v[0]), float(v[1]), float(v[2])))
                        for v in verts]
                world_min = [min(p[i] for p in wpts) for i in range(3)]
                world_max = [max(p[i] for p in wpts) for i in range(3)]

            mesh_idx = len(meshes)
            nodes[node_idx]['mesh'] = mesh_idx
            meshes.append({
                'node': node_idx,
                'geom': geom_id,
                'scene': scene_idx,
                'vertex_count': vcount,
                'index_count': icount,
                'texture_id': tex_id,
                'alpha_mode': alpha_mode,
                'flags': flags,
                'mat_name': o.get('material') or '',
                'tex_name': tex_name,
                'tex_qualified': qualified if tex_name else '',
                'mat_color': mat_color,
                'uv_scale': uv_scale,
                'uv_bounds': uv_bounds,
                'local_min': local_min,
                'local_max': local_max,
                'world_min': world_min,
                'world_max': world_max,
            })

        # v2 authored animation: tracks for this scene's packed
        # dynamic meshes + ParticleSys emitters (venue scenes only).
        if venue and not lamps:
            world_by_name = {
                n['name']: n['world']
                for n in nodes[scene_node_start:]}
            for mesh_idx in range(scene_mesh_start, len(meshes)):
                mrec = meshes[mesh_idx]
                if not (mrec['flags'] & MESH_FLAG_DYNAMIC):
                    continue
                t = _venue_track_samples(
                    objects, obj_by_name, parent_of,
                    nodes[mrec['node']]['name'], mrec)
                if t is None:
                    continue
                period_ms, mode, samples = t
                anim_tracks.append({
                    'mesh': mesh_idx,
                    'period_ms': period_ms,
                    'mode': mode,
                    'has_mat': 1 if any(
                        s[1] != list(mrec.get('mat_color') or
                                     [1.0, 1.0, 1.0, 1.0])
                        for s in samples) else 0,
                    'samples': samples,
                })
                stats['venue_anim_tracks'] = \
                    stats.get('venue_anim_tracks', 0) + 1
            for p in _venue_particles(
                    scene, objects, obj_by_name, world_by_name,
                    tex_id_map, category, stem, scene_idx, venue_masks):
                particles.append(p)
                stats['venue_particles'] = \
                    stats.get('venue_particles', 0) + 1

        scenes_meta.append({
            'id': scene_id,
            'stem': stem,
            'source_rel': rel,
            'node_start': scene_node_start,
            'node_count': len(nodes) - scene_node_start,
            'mesh_start': scene_mesh_start,
            'mesh_count': len(meshes) - scene_mesh_start,
            'warnings': len(scene.get('warnings') or []),
        })
        stats['scenes'] += 1

    stats['nodes'] = len(nodes)
    stats['meshes'] = len(meshes)
    stats['geoms'] = len(geoms)
    return {
        'scenes': scenes_meta,
        'nodes': nodes,
        'meshes': meshes,
        'geoms': geoms,
        'vertex_buf': bytes(vertex_buf),
        'index_buf': bytes(index_buf),
        'anim_tracks': anim_tracks,
        'particles': particles,
        'unmapped_tex': unmapped_tex,
        'stats': stats,
    }


def pack_section(data):
    """Serialise the collected tables into the mesh_art section bytes."""
    nodes = data['nodes']
    meshes = data['meshes']
    geoms = data['geoms']
    total_verts = len(data['vertex_buf']) // VERTEX_STRIDE
    total_indices = len(data['index_buf']) // 2
    node_off = HEADER_BYTES
    mesh_off = node_off + len(nodes) * NODE_STRIDE
    geom_off = mesh_off + len(meshes) * MESH_STRIDE
    vertex_off = geom_off + len(geoms) * GEOM_STRIDE
    index_off = vertex_off + len(data['vertex_buf'])

    tracks = data.get('anim_tracks') or []
    particles = data.get('particles') or []
    total_samples = sum(len(t['samples']) for t in tracks)
    anim_off = index_off + len(data['index_buf'])
    particle_off = anim_off + len(tracks) * ANIM_TRACK_STRIDE \
        + total_samples * ANIM_SAMPLE_STRIDE

    out = bytearray()
    out += struct.pack(
        '<4s13I2I', b'GHMA', VERSION, len(data['scenes']), len(nodes),
        len(meshes), len(geoms), total_verts, total_indices, VERTEX_STRIDE,
        node_off, mesh_off, geom_off, vertex_off, index_off,
        anim_off, particle_off)
    assert len(out) == HEADER_BYTES
    for n in nodes:
        out += struct.pack(
            '<IIiiII', n['kind'], n['scene'], n['parent'], n['mesh'],
            n['flags'], n['draw_order'])
        out += struct.pack('<12f', *n['local'])
        out += struct.pack('<12f', *n['world'])
        out += struct.pack('<3f', *n['cam'])
    assert len(out) == mesh_off, (len(out), mesh_off)
    for m in meshes:
        out += struct.pack(
            '<IiiIII', m['node'], m['geom'], m['scene'], m['vertex_count'],
            m['index_count'], m['texture_id'] & 0xFFFFFFFF)
        # texture_id is signed; the field above stored it as u32 bits.
        out += struct.pack('<II', m['alpha_mode'], m['flags'])
        out += struct.pack('<4f', *m['mat_color'])
        out += struct.pack('<2f', *m['uv_scale'])
        out += struct.pack('<4f', *m['uv_bounds'])
        out += struct.pack('<3f', *m['local_min'])
        out += struct.pack('<3f', *m['local_max'])
        out += struct.pack('<3f', *m['world_min'])
        out += struct.pack('<3f', *m['world_max'])
    assert len(out) == geom_off, (len(out), geom_off)
    for g in geoms:
        out += struct.pack('<6I', g['vertex_start'], g['vertex_count'],
                           g['index_start'], g['index_count'], 0, 0)
    assert len(out) == vertex_off, (len(out), vertex_off)
    out += data['vertex_buf']
    assert len(out) == index_off, (len(out), index_off)
    out += data['index_buf']
    assert len(out) == anim_off, (len(out), anim_off)
    sample_cursor = 0
    for t in tracks:
        out += struct.pack(
            '<6I4I', t['mesh'], len(t['samples']), t['period_ms'],
            t['mode'], sample_cursor, t['has_mat'], 0, 0, 0, 0)
        sample_cursor += len(t['samples'])
    assert len(out) == anim_off + len(tracks) * ANIM_TRACK_STRIDE, len(out)
    # samples follow the descriptors in track order
    for t in tracks:
        for offset12, rgba4 in t['samples']:
            out += struct.pack('<12f4f', *[float(x) for x in offset12],
                               *[float(x) for x in rgba4])
    assert len(out) == particle_off, (len(out), particle_off)
    for p in particles:
        out += struct.pack(
            '<IiII3ff2I', p['scene'], p['texture_id'], p['kind'], p['state'],
            p['pos'][0], p['pos'][1], p['pos'][2], 0.0, 0, 0)
    offsets = {
        'node_off': node_off, 'mesh_off': mesh_off, 'geom_off': geom_off,
        'vertex_off': vertex_off, 'index_off': index_off,
        'anim_off': anim_off, 'particle_off': particle_off,
        'track_count': len(tracks), 'sample_count': total_samples,
        'particle_count': len(particles),
        'total_verts': total_verts, 'total_indices': total_indices,
    }
    return bytes(out), offsets


def prefix_and_font_len():
    """(prefix_len, milo_len, font_len): byte ranges before mesh_art."""
    prefix_len = build_milo_art.prefix_layout()
    milo_meta = os.path.join(PORT, 'src/milo_art_meta.blood')
    milo_len = _parse_const(milo_meta, 'MILO_ART_BYTES')
    milo_off = _parse_const(milo_meta, 'MILO_ART_FILE_OFFSET')
    if milo_off != prefix_len:
        raise RuntimeError(f'milo_art starts at {milo_off} but the ui.bin '
                           f'prefix is {prefix_len} bytes; regenerate '
                           'milo_art_meta.blood with build_milo_art.py')
    font_meta = os.path.join(PORT, 'src/font_art_meta.blood')
    font_len = _parse_const(font_meta, 'FONT_ART_BYTES')
    font_off = _parse_const(font_meta, 'FONT_ART_FILE_OFFSET')
    if font_off != prefix_len + milo_len:
        raise RuntimeError(f'font_art starts at {font_off} but prefix+milo '
                           f'is {prefix_len + milo_len}; regenerate '
                           'font_art_meta.blood with build_font_art.py')
    return prefix_len, milo_len, font_len


def ensure_prefix_and_font():
    """Return (prefix+milo+font bytes, prefix_len) for ui.bin.

    Reuses the existing ui.bin when it already holds the full prefix +
    milo_art + font_art bytes (the common case); otherwise rebuilds
    via build_font_art.main() (which rebuilds prefix+milo itself).
    Any previous mesh_art section is truncated away.
    """
    ui_path = os.path.join(PORT, 'assets/ui.bin')
    prefix_len, milo_len, font_len = prefix_and_font_len()
    need = prefix_len + milo_len + font_len
    if not (os.path.isfile(ui_path) and os.path.getsize(ui_path) >= need):
        build_font_art.main()
        prefix_len, milo_len, font_len = prefix_and_font_len()
        need = prefix_len + milo_len + font_len
    with open(ui_path, 'rb') as fh:
        data = fh.read(need)
    if len(data) != need:
        raise RuntimeError(f'{ui_path} shorter than expected '
                           f'prefix+milo+font {need} bytes')
    if data[:4] != b'GHUI':
        raise RuntimeError(f'{ui_path} does not start with GHUI header')
    return data, prefix_len


def _fmt_array(lines, name, typ, vals):
    lines.append(f'pub const {name}: [{typ}; {len(vals)}] = [')
    for i in range(0, len(vals), 16):
        lines.append('    ' + ', '.join(str(v) for v in vals[i:i + 16]) + ',')
    lines.append(']')


def _fmt_str_array(lines, name, vals):
    lines.append(f'pub const {name}: [str; {len(vals)}] = [')
    for v in vals:
        esc = v.replace('\\', '\\\\').replace('"', '\\"')
        lines.append(f'    "{esc}"')
    lines.append(']')


def write_meta(data, offsets, file_offset, section_len):
    scenes = data['scenes']
    nodes = data['nodes']
    meshes = data['meshes']
    geoms = data['geoms']
    lines = ['namespace mesh_art_meta', '']
    lines.append('// Generated by tools/build_mesh_art.py from the original')
    lines.append('// .milo_ps2 scenes via tools/milo_scene.py. Do not edit')
    lines.append('// by hand. See docs/mesh_art_format.md for the full')
    lines.append('// binary layout. Binary tables (node/mesh/geometry')
    lines.append('// records, vertex/index buffers) live in the mesh_art')
    lines.append('// section of ui.bin at the offsets below; this file')
    lines.append('// holds the counts, the section-relative buffer')
    lines.append('// offsets, scene node/mesh ranges, and the name')
    lines.append('// tables (scene ids are "<category>/<stem>").')
    lines.append('')
    lines.append(f'pub const MESH_ART_BYTES: u64 = {section_len}u64')
    lines.append(f'pub const MESH_ART_FILE_OFFSET: u64 = {file_offset}u64')
    lines.append(f'pub const VERSION: u64 = {VERSION}u64')
    lines.append(f'pub const HEADER_BYTES: u64 = {HEADER_BYTES}u64')
    lines.append(f'pub const SCENE_COUNT: u64 = {len(scenes)}u64')
    lines.append(f'pub const NODE_COUNT: u64 = {len(nodes)}u64')
    lines.append(f'pub const MESH_COUNT: u64 = {len(meshes)}u64')
    lines.append(f'pub const GEOM_COUNT: u64 = {len(geoms)}u64')
    lines.append(f'pub const TOTAL_VERTS: u64 = {offsets["total_verts"]}u64')
    lines.append(f'pub const TOTAL_INDICES: u64 = {offsets["total_indices"]}u64')
    lines.append(f'pub const VERTEX_STRIDE: u64 = {VERTEX_STRIDE}u64')
    lines.append(f'pub const NODE_STRIDE: u64 = {NODE_STRIDE}u64')
    lines.append(f'pub const MESH_STRIDE: u64 = {MESH_STRIDE}u64')
    lines.append(f'pub const GEOM_STRIDE: u64 = {GEOM_STRIDE}u64')
    lines.append(f'pub const NODE_TABLE_OFF: u64 = {offsets["node_off"]}u64')
    lines.append(f'pub const MESH_TABLE_OFF: u64 = {offsets["mesh_off"]}u64')
    lines.append(f'pub const GEOM_TABLE_OFF: u64 = {offsets["geom_off"]}u64')
    lines.append(f'pub const VERTEX_BUF_OFF: u64 = {offsets["vertex_off"]}u64')
    lines.append(f'pub const INDEX_BUF_OFF: u64 = {offsets["index_off"]}u64')
    lines.append(f'pub const ANIM_TABLE_OFF: u64 = {offsets["anim_off"]}u64')
    lines.append(f'pub const PARTICLE_TABLE_OFF: u64 = {offsets["particle_off"]}u64')
    lines.append(f'pub const ANIM_TRACK_COUNT: u64 = {offsets["track_count"]}u64')
    lines.append(f'pub const ANIM_SAMPLE_COUNT: u64 = {offsets["sample_count"]}u64')
    lines.append(f'pub const PARTICLE_COUNT: u64 = {offsets["particle_count"]}u64')
    lines.append(f'pub const ANIM_TRACK_STRIDE: u64 = {ANIM_TRACK_STRIDE}u64')
    lines.append(f'pub const ANIM_SAMPLE_STRIDE: u64 = {ANIM_SAMPLE_STRIDE}u64')
    lines.append(f'pub const PARTICLE_STRIDE: u64 = {PARTICLE_STRIDE}u64')
    _fmt_str_array(lines, 'SCENE_IDS', [s['id'] for s in scenes])
    _fmt_str_array(lines, 'SCENE_STEMS', [s['stem'] for s in scenes])
    _fmt_str_array(lines, 'SCENE_SOURCE_RELS', [s['source_rel'] for s in scenes])
    _fmt_array(lines, 'SCENE_NODE_START', 'u32', [s['node_start'] for s in scenes])
    _fmt_array(lines, 'SCENE_NODE_COUNT', 'u32', [s['node_count'] for s in scenes])
    _fmt_array(lines, 'SCENE_MESH_START', 'u32', [s['mesh_start'] for s in scenes])
    _fmt_array(lines, 'SCENE_MESH_COUNT', 'u32', [s['mesh_count'] for s in scenes])
    _fmt_str_array(lines, 'NODE_IDS', [n['name'] for n in nodes])
    _fmt_str_array(lines, 'MESH_MAT_NAMES', [m['mat_name'] for m in meshes])
    _fmt_str_array(lines, 'MESH_TEX_NAMES', [m['tex_name'] for m in meshes])
    _fmt_str_array(lines, 'MESH_TEX_QUALIFIED', [m['tex_qualified'] for m in meshes])
    _fmt_str_array(lines, 'GEOM_IDS', [g['public_id'] for g in geoms])
    # Stage colour of each authored LightPreset keyframe (0xRRGGBB),
    # [venue][category][frame]; gh.scene_render.venue_light_tint.
    path = os.path.join(PORT, 'src/mesh_art_meta.blood')
    with open(path, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    return section_len


def _check_state_size(total):
    src_path = os.path.join(PORT, 'src/state.blood')
    m = re.search(r'mesh_art: \[u8; (\d+)\]', open(src_path).read())
    if not m:
        raise RuntimeError('Game.mesh_art not found in port/src/state.blood; '
                           'append pub mesh_art: [u8; N] there first')
    if int(m.group(1)) != total:
        raise RuntimeError(
            f'Game.mesh_art holds {m.group(1)} bytes but the packed '
            f'mesh_art section is {total}; update state.blood to match')


def _write_lamp_meta(data, tex_id_map):
    """lamp_meta.blood, which names the packed meshes and textures."""
    by_name = {}
    for scene_rec in data['scenes']:
        category, venue = scene_rec['id'].split('/')
        if category != 'lamps':
            continue
        for i in range(scene_rec['mesh_start'], scene_rec['mesh_start'] + scene_rec['mesh_count']):
            by_name[venue, data['nodes'][data['meshes'][i]['node']]['name']] = i

    def tex_index(venue, name):
        obj = next((o for o in lamp_scene.scene(venue)['objects']
                    if o['type'] == 'Tex' and o['name'] == name), {})
        for stem in (name, obj.get('filename') or name):
            for owner in (venue, 'shared'):
                qid = build_milo_art._qualified_id('world', owner, stem)
                if qid in tex_id_map:
                    return tex_id_map[qid]
        return None

    lamp_scene.write_meta(lambda venue, name: by_name.get((venue, name), -1), tex_index)

    kinds = {'world': 'geom', 'lamps': 'lighting'}
    animated = {}
    for scene_rec in data['scenes']:
        category, venue = scene_rec['id'].split('/')
        if category not in kinds:
            continue
        for i in range(scene_rec['mesh_start'], scene_rec['mesh_start'] + scene_rec['mesh_count']):
            animated[venue, kinds[category], data['nodes'][data['meshes'][i]['node']]['name']] = i

    def frame_index(venue, filename):
        for category, owner in (('anim', venue), ('world', venue), ('world', 'shared')):
            qid = build_milo_art._qualified_id(category, owner, filename)
            if qid in tex_id_map:
                return tex_id_map[qid]
        return None

    venue_anim.write_meta(lambda venue, kind, name: animated.get((venue, kind, name)), frame_index)


def main():
    expanded = bui.find_expanded()
    tex_id_map = miloart_id_map()
    data = collect(expanded, tex_id_map)
    section, offsets = pack_section(data)
    if len(section) > MAX_SECTION_BYTES:
        print(f'warning: mesh_art section {len(section)} bytes exceeds '
              f'aim of {MAX_SECTION_BYTES}')
    _check_state_size(len(section))
    prefix_len, milo_len, font_len = prefix_and_font_len()
    file_offset = prefix_len + milo_len + font_len
    prefix, _plen = ensure_prefix_and_font()
    _write_lamp_meta(data, tex_id_map)
    total = write_meta(data, offsets, file_offset, len(section))
    assert total == len(section)
    assert len(prefix) == file_offset
    out = prefix + section
    for rel in ('assets/ui.bin', 'web/data/ui.bin'):
        dest = os.path.join(PORT, *rel.split('/'))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, 'wb') as fh:
            fh.write(out)
    st = data['stats']
    print('mesh_art', len(section), 'bytes,', st['scenes'], 'scenes,',
          st['nodes'], 'nodes,', st['meshes'], 'mesh instances,',
          st['geoms'], 'unique geometries,', offsets['total_verts'],
          'pool verts (source', st['source_verts'], '),',
          offsets['total_indices'], 'pool indices (source faces',
          st['source_faces'], ') | ui.bin', len(out),
          'prefix+milo+font', file_offset, 'mesh at', file_offset,
          '| expanded', expanded)
    print(f"  venue-skipped meshes {st['venue_skipped_meshes']}, "
          f"venue-dynamic meshes {st['venue_dynamic_meshes']}, "
          f"anim tracks {offsets['track_count']} "
          f"({offsets['sample_count']} samples), "
          f"particles {offsets['particle_count']}")
    print(f"  rep instances {st['rep_instances']}, no-geometry meshes "
          f"{st['no_geometry']}, world-fallback nodes "
          f"{st['world_fallback_nodes']}, textures mapped "
          f"{st['tex_mapped']}, unmapped meshes "
          f"{st['tex_unmapped_meshes']} (external/reference "
          f"{st['external_tex_meshes']})")
    for s in data['scenes']:
        print(f"  {s['id']:28} nodes {s['node_count']:4} "
              f"meshes {s['mesh_count']:3} (parser warnings "
              f"{s['warnings']})  {s['source_rel']}")
    if data['unmapped_tex']:
        print('  unmapped textures (texture_id=-1, name kept):')
        for (scene_id, mat_name, tex_name, qual), count in sorted(
                data['unmapped_tex'].items()):
            print(f'    {scene_id} {mat_name} -> {tex_name} '
                  f'({qual or "no qualified id"}) x{count}')


if __name__ == '__main__':
    main()
