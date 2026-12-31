#!/usr/bin/env python3
"""Pack posed 3D character rigs into a trailing ``char_art`` ui.bin section.

Reads the original skinned character .milo_ps2 geometry + CharClip
animation sets with tools/milo_char.py (Trans bone pivots, CharBone
entries, CharClipSamples channels, Mesh group remainders with bone
palettes and offset matrices; see docs/char_clip_format.md) and
appends a new section AFTER mesh_art in port/assets/ui.bin (and
port/web/data/ui.bin).  All pre-existing sections keep their exact
bytes and offsets; this tool truncates any previous char_art section
(at the end of mesh_art) and re-appends it, so it is idempotent when
run after tools/build_mesh_art.py (build_visual_assets.py does:
build_ui_assets -> build_milo_art -> build_font_art -> build_mesh_art
-> build_char_art).  Running build_mesh_art.py alone drops the
char_art section again; the Blood loader then simply leaves
char_art_loaded == 0 and the port keeps its 2D status-art performers.

What is baked (all from original geometry/textures/clips):

* Guitarist rigs for the ten outfits the played songs use
  (art_meta.SONG_STATUS values -> char/<outfit>/og/gen/<outfit>.milo_ps2,
  lod1 group).  Their guitar is not here: tools/build_band.py packs
  every guitar, the singers and the keyboardist into band.bin, and the
  runtime loads the ones a song needs.
* Bassist (char/metal_bass lod1, its merged bass guitar included),
  drummer (char/metal_drummer lod1) plus one drum kit
  (char/og/drums/gen/dw_battle_drums.milo_ps2) aligned in front of
  the drummer in bind space.
* Crowd male01..06 + female01..05 (their only level of detail), without
  the cheat-code monkey/eyeball heads.  The per-hand gesture meshes are
  tagged with a variant id; the runtime draws only the variant matching
  the playing clip's ``set_hand`` enter event.
* Bake-time stand-ins for engine behaviour: unskinned meshes are placed
  at parent * local, arm twist bones follow their limb, env-mapped
  materials get sphere-map UVs from the bind normals, material colours
  are multiplied into the textures.

Clips are baked once into a shared clip library keyed by bone name
(one set of tracks serves every guitarist outfit): the full+one
channel sets are merged per clip (disjoint on this disc; overlaps
are reported), bone_facing root-motion tracks are dropped (the
runtime placement owns the root), and each track is resampled at
12 keys/second (crowd: 8).  Quaternions are stored as s16
( /32767, sign-aligned), rotations as s16 (x1638.4 rad), positions
as f32 -- the same quantisation the disc format itself uses.
CLIP_SPECS lists the baked clips (ids are the CLIP_* constants in
char_art_meta.blood); crowd_meta() writes the crowd group tables.

Section layout (little-endian, section-relative offsets): see
docs/char_clip_format.md and port/src/char_art_meta.blood.
Runtime access is port/src/char_art.blood (data API) plus the pose /
skin / draw code in port/src/char_stage.blood.  Game.char_art in
port/src/state.blood is exactly CHAR_ART_BYTES long; this tool
refuses metadata that disagrees (same pattern as build_mesh_art.py).
"""
import functools
import hashlib
import math
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_milo_art  # noqa: E402
import build_ui_assets as bui  # noqa: E402
import milo_char  # noqa: E402
import milo_ps2_decomp  # noqa: E402
import milo_scene  # noqa: E402

ROOT = bui.ROOT
PORT = bui.PORT
VERSION = 2
HEADER_BYTES = 128
RIG_STRIDE = 64
BONE_STRIDE = 64
MESH_STRIDE = 240
TEXREC_STRIDE = 16
CLIP_STRIDE = 32
TRACK_STRIDE = 16
BIND_STRIDE = 16
VERTEX_STRIDE = 28
STRAND_STRIDE = 72
HAIR_POINT_STRIDE = 24
HAIR_MAX_POINTS = 12  # hair.blood MAX_POINTS

# Roles (mirror gh.charart ROLE_*).
ROLE_GUITARIST = 0
ROLE_SINGER = 1
ROLE_BASSIST = 2
ROLE_DRUMMER = 3
ROLE_CROWD_MALE = 4
ROLE_CROWD_FEMALE = 5
ROLE_KIT = 6

# Hand variants (mirror gh.charart HAND_*).
HAND_NONE = 0
HAND_CLAP = 1
HAND_FIST = 2
HAND_DEVIL = 3
HAND_LIGHTER = 4
HAND_BY_NAME = {"clap": HAND_CLAP, "fist": HAND_FIST,
                "devil": HAND_DEVIL, "lighter": HAND_LIGHTER}

# Guitarist outfits: every one a player can pick (career_state OUTFIT_STEMS,
# whose order is that of the status sprites and of art_meta.SONG_STATUS).
GTR_OUTFITS = dict(enumerate((
    "alterna1 alterna2 classic deathmetal1 deathmetal2 funk1 glam1 glam2 "
    "goth1 goth2 grim metal1 metal2 punk1 punk2 rock1 rock2 rockabill1 "
    "rockabill2").split()))

# Drum kit per venue, in venue order (char_objects.dtb lists the eight
# dw_<venue>_drums kits; they are matched to the venues by name).
DRUM_KITS = ("battle small1 small2 big theatre fest arena stone").split()

# Baked clip library: (clip id name, source rel, clip name).
CLIP_SPECS = [
    ("gtr_base", "char/punk1/anims/gen/punk1_main.milo_ps2", "stand_fast_01"),
    ("gtr_extreme", "char/punk1/anims/gen/punk1_main.milo_ps2", "extreme_fast_01"),
    ("gtr_strum", "char/punk1/anims/gen/punk1_strum.milo_ps2", "strum_pick_01"),
    ("gtr_fret", "char/punk1/anims/gen/punk1_fret.milo_ps2", "finger_open"),
    ("bass_idle", "char/metal_bass/anims/gen/bass_main.milo_ps2", "bassist_idle_fast_01"),
    ("bass_active", "char/metal_bass/anims/gen/bass_main.milo_ps2", "bassist_active_fast_01"),
    ("drum_idle", "char/metal_drummer/anims/gen/drummer_main.milo_ps2", "drummer_idle"),
    ("drum_active", "char/metal_drummer/anims/gen/drummer_main.milo_ps2", "drummer_active_fast_normal"),
    ("crowd_m_idle", "char/crowd/anims/gen/male1_main.milo_ps2", "male01_idle_02"),
    ("crowd_m_dance", "char/crowd/anims/gen/male1_main.milo_ps2", "male01_dance"),
    ("crowd_m_clap", "char/crowd/anims/gen/male1_main.milo_ps2", "male01_clap"),
    ("crowd_m_lighter", "char/crowd/anims/gen/male1_main.milo_ps2", "male01_lighter_fast"),
    ("crowd_m_bad", "char/crowd/anims/gen/male1_main.milo_ps2", "male01_bad"),
    ("crowd_f_idle", "char/crowd/anims/gen/female_main.milo_ps2", "female01_idle_01"),
    ("crowd_f_dance", "char/crowd/anims/gen/female_main.milo_ps2", "female01_dance"),
    ("crowd_f_clap", "char/crowd/anims/gen/female_main.milo_ps2", "female01_clap"),
    ("crowd_f_lighter", "char/crowd/anims/gen/female_main.milo_ps2", "female01_lighter_fast"),
    ("crowd_f_bad", "char/crowd/anims/gen/female_main.milo_ps2", "female01_bad"),
]
_BAND = {
    "gtr": "char/punk1/anims/gen/punk1_main.milo_ps2",
    "bass": "char/metal_bass/anims/gen/bass_main.milo_ps2",
    "drum": "char/metal_drummer/anims/gen/drummer_main.milo_ps2",
}
for _id, _clip in (
        ("gtr_idle", "idle_fast_01"), ("gtr_medium", "stand_medium_02"),
        ("gtr_extreme_medium", "extreme_medium_01"),
        ("gtr_bad", "stand_bad_01"), ("gtr_solo", "stand_fast_02"),
        ("gtr_intro", "intro_01"), ("gtr_win", "win_01"),
        ("gtr_lose", "lose_01"), ("gtr_lose_idle", "lose_idle_1"),
        ("gtr_starpower", "special_02"),
        ("bass_medium", "bassist_active_medium_01"),
        ("bass_bad", "bassist_idle_medium_01"),
        ("bass_intro", "bassist_intro"), ("bass_win", "bassist_win"),
        ("bass_lose", "bassist_lose"),
        ("drum_medium", "drummer_active_medium_normal"),
        ("drum_nobeat", "drummer_active_fast_nosnare"),
        ("drum_half", "drummer_active_fast_half"),
        ("drum_double", "drummer_active_fast_double"),
        ("drum_win", "drummer_win"), ("drum_lose", "drummer_lose")):
    CLIP_SPECS.append((_id, _BAND[_id.split("_")[0]], _clip))

# Crowd CharClipGroups, in table order (CROWD_GROUP_NAMES).  Each anim
# set keeps up to CROWD_PICKS clips per group, chosen from the members
# the original CharClipGroup lists (checked at build time).
CROWD_GROUPS = ["bad", "ok", "great", "idle", "lighter_slow",
                "lighter_fast"]
CROWD_PICKS = 3
# anim set -> (clip id prefix, in-file clip prefix, picks per group)
_MALE_PICKS = [["bad", "boo"], ["ok", "idle_01"],
               ["dance", "clap", "2armpump_01"], ["idle_02", "idle_01"],
               ["lighter_slow"], ["lighter_fast"]]
CROWD_SETS = [
    ("male1_main", "crowd_m", "male01_", _MALE_PICKS),
    ("male2_main", "crowd_m2", "male02_", _MALE_PICKS),
    ("female_main", "crowd_f", "female01_",
     [["bad", "boo"], ["ok", "headbop_01"],
      ["dance", "clap", "2armpump_01"], ["idle_01", "idle_02"],
      ["lighter_slow_01", "lighter_slow_02"], ["lighter_fast"]]),
]
# ids of the clips that predate the group tables keep their names
_CROWD_ALIASES = {
    ("male1_main", "idle_02"): "crowd_m_idle",
    ("male1_main", "lighter_fast"): "crowd_m_lighter",
    ("female_main", "idle_01"): "crowd_f_idle",
    ("female_main", "lighter_fast"): "crowd_f_lighter",
}
# CROWD_SET_CLIPS[set][group] = clip ids
CROWD_SET_CLIPS = []


def _crowd_specs():
    have = {(rel, clip): name for name, rel, clip in CLIP_SPECS}
    for set_name, prefix, clip_prefix, picks in CROWD_SETS:
        rel = f"char/crowd/anims/gen/{set_name}.milo_ps2"
        groups = []
        for names in picks:
            ids = []
            for short in names:
                clip = clip_prefix + short
                if (rel, clip) not in have:
                    cid = _CROWD_ALIASES.get((set_name, short),
                                             f"{prefix}_{short}")
                    have[(rel, clip)] = cid
                    CLIP_SPECS.append((cid, rel, clip))
                ids.append(next(i for i, sp in enumerate(CLIP_SPECS)
                                if sp[1] == rel and sp[2] == clip))
            groups.append(ids)
        CROWD_SET_CLIPS.append(groups)


_crowd_specs()

# Crowd models in gh.stageworld CROWD_MODELS order.
CROWD_MODELS = ([("male", i) for i in range(1, 7)]
                + [("female", i) for i in range(1, 6)])

CLIP_ID = {name: i for i, (name, _r, _c) in enumerate(CLIP_SPECS)}


def _role_clips(prefix):
    return [i for i, sp in enumerate(CLIP_SPECS)
            if sp[0].startswith(prefix + "_")]


# Rig -> clip ids it binds.  Every crowd rig binds every crowd clip
# (same bone names), so any table row can drive any figure.
RIG_CLIPS = {
    ROLE_GUITARIST: _role_clips("gtr"),
    ROLE_BASSIST: _role_clips("bass"),
    ROLE_DRUMMER: _role_clips("drum"),
    ROLE_CROWD_MALE: [i for i, sp in enumerate(CLIP_SPECS)
                      if sp[0].startswith("crowd_")],
}
RIG_CLIPS[ROLE_CROWD_FEMALE] = RIG_CLIPS[ROLE_CROWD_MALE]
RIG_CLIPS[ROLE_KIT] = []

# Cheat-code crowd heads (char_objects.dtb eyeball_crowd_heads /
# monkey_crowd_heads, hidden by default) and the unused drum stand-in.
HIDDEN_MESHES = {"eye.mesh", "monkey.mesh", "fake-drum.mesh"}

# Bones the stage code looks up by name, baked even without skin.
LOOKUP_BONES = ["bone_spine1.mesh", "bone_spine2.mesh", "bone_spine3.mesh",
                "bone_neck.mesh", "bone_head.mesh"]
# Guitar-file transforms baked into guitarist rigs: the hand IK targets
# the clips animate and the neck spots the camera shots aim at.
GUITAR_BONES = ["bone_fret.mesh", "bone_fret_hand.mesh", "bone_strum.mesh",
                "bone_strum_hand.mesh", "spot_neck_fret01.mesh",
                "spot_neck_fret09.mesh", "spot_neck_fret20.mesh"]

BAKE_FPS = 12  # resampled keys per authored second
CROWD_BAKE_FPS = 8  # ~40-150 px figures


# ---------------------------------------------------------------- matrices
def m4_from_cols(c):
    M = [[0.0] * 4 for _ in range(4)]
    for col in range(3):
        for row in range(3):
            M[row][col] = c[col * 3 + row]
    for row in range(3):
        M[row][3] = c[9 + row]
    M[3] = [0.0, 0.0, 0.0, 1.0]
    return M


def cols_from_m4(M):
    out = [0.0] * 12
    for col in range(3):
        for row in range(3):
            out[col * 3 + row] = M[row][col]
    for row in range(3):
        out[9 + row] = M[row][3]
    return out


def m4_mul(A, B):
    return [[sum(A[i][k] * B[k][j] for k in range(4)) for j in range(4)]
            for i in range(4)]


def m4_apply(M, p):
    return tuple(M[i][0] * p[0] + M[i][1] * p[1] + M[i][2] * p[2] + M[i][3]
                 for i in range(3))


def m4_inv(M):
    A = [row[:] + [1.0 if i == j else 0.0 for j in range(4)]
         for i, row in enumerate(M)]
    for col in range(4):
        piv = max(range(col, 4), key=lambda r: abs(A[r][col]))
        if abs(A[piv][col]) < 1e-20:
            raise ValueError("singular matrix")
        A[col], A[piv] = A[piv], A[col]
        pv = A[col][col]
        A[col] = [x / pv for x in A[col]]
        for r in range(4):
            if r != col and A[r][col] != 0.0:
                f = A[r][col]
                A[r] = [x - f * y for x, y in zip(A[r], A[col])]
    return [row[4:] for row in A]


def m4_translate(x, y, z):
    return [[1, 0, 0, x], [0, 1, 0, y], [0, 0, 1, z], [0, 0, 0, 1]]


# ---------------------------------------------------------------- loading
def parse_hair(seg):
    """CharHair rev 2 (FUN_00178350): coefficients and strands."""
    r = milo_char._R(seg)
    if r.u32() != 2:
        raise RuntimeError("CharHair: unknown revision")
    r.header()
    coeffs = r.floats(6)  # stiffness torsion inertia gravity weight friction
    strands = []
    for _ in range(r.u32()):
        root = r.string()
        r.f32()  # angle, already in the matrices
        points = []
        for _p in range(r.u32()):
            r.floats(3)  # saved position; the solver starts from the bones
            points.append({"bone": r.string(), "length": r.f32(),
                           "collide": r.u32(), "with": r.string(),
                           "radius": r.f32(), "align": r.f32()})
        r.floats(9)  # unrotated root matrix
        strands.append({"root": root, "points": points,
                        "root_mat": list(r.floats(9))})
    return {"coeffs": list(coeffs), "strands": strands,
            "simulate": r.u8() != 0}


def load_character(expanded, rel, skin=True):
    """Parse one character .milo_ps2 (geom or prop file); props pass
    skin=False, as their skinning data is not needed."""
    path = os.path.join(expanded, *rel.split("/"))
    if not os.path.isfile(path):
        raise RuntimeError(f"char file missing: {path}")
    scene = milo_scene.parse_scene(path)
    segs, _root = milo_char.load_segments(path)
    trans = {}
    meshes = {}
    groups = {}
    hair = {}
    for typ, name in _root["toc"]:
        seg = segs[(typ, name)][0]
        if typ == "CharHair":
            hair[name] = parse_hair(seg)
        elif typ == "Trans":
            trans[name] = milo_char.parse_trans(seg)
        elif typ == "Group":
            w = []
            g, _rd = milo_scene.parse_group(
                seg, w, name, set(n for _t, n in _root["toc"]))
            groups[name] = g.get("children") or []
        elif typ == "Mesh":
            w = []
            mo, rd = milo_scene.parse_mesh(seg, w, name)
            rem_raw = seg[rd.pos:]
            try:
                rem = milo_char.parse_mesh_remainder(rem_raw)
            except Exception as e:
                if skin:
                    raise RuntimeError(f"{rel} {name}: remainder: {e}")
                rem = None
            meshes[name] = {"obj": mo, "rem": rem}
    mats = {o["name"]: o for o in scene["objects"] if o["type"] == "Mat"}
    # decoded textures by TOC tex name
    tex_rgba = {}
    stream = scene["_stream"]
    for o in scene["objects"]:
        if o["type"] != "Tex":
            continue
        rec = scene["_tex_by_off"].get(o["stream_offset"])
        if rec is None or not rec.get("embedded"):
            continue
        w, h, rgba = milo_ps2_decomp.decode_texture(stream, rec)
        tex_rgba[o["name"]] = (w, h, rgba)
    return {"trans": trans, "meshes": meshes, "groups": groups,
            "mats": mats, "tex_rgba": tex_rgba, "scene": scene,
            "hair": hair}


@functools.lru_cache(maxsize=None)
def _clip_segments(path):
    return milo_char.load_segments(path)


def load_clip(expanded, rel, clip_name):
    path = os.path.join(expanded, *rel.split("/"))
    segs, _root = _clip_segments(path)
    seg = segs[("CharClipSamples", clip_name)][0]
    return milo_char.parse_clip_samples_full(seg)


def bind_worlds(trans):
    """World matrix per Trans name composed from Trans parent chains
    (parents outside the Trans set are treated as the identity root,
    exactly like the runtime pose composition)."""
    worlds = {}

    def world(name, stack=()):
        if name in worlds:
            return worlds[name]
        tr = trans[name]
        L = m4_from_cols(tr["local"])
        p = tr["parent"]
        if p in trans and p != name and p not in stack:
            W = m4_mul(world(p, stack + (name,)), L)
        else:
            W = L
        worlds[name] = W
        return W

    for name in trans:
        world(name)
    return worlds


def resolve_mesh(char, mesh_name):
    """(verts, indices, rem, is_rep) following rep chains."""
    info = char["meshes"][mesh_name]
    mo = info["obj"]
    verts = mo["_verts"]
    if verts:
        return verts, mo["_indices_full"], info["rem"], False
    seen = {mesh_name}
    rep = mo.get("rep_name") or ""
    while rep and rep not in seen:
        seen.add(rep)
        rinfo = char["meshes"].get(rep)
        if rinfo is None:
            break
        rmo = rinfo["obj"]
        if rmo["_verts"]:
            return rmo["_verts"], rmo["_indices_full"], rinfo["rem"], True
        rep = rmo.get("rep_name") or ""
    return [], [], info["rem"], False


def mesh_tex(char, mesh_obj):
    """(tex_name, uv_scale, rgba or None) for a mesh's material."""
    mat = char["mats"].get(mesh_obj.get("material") or "")
    if mat is None:
        return "", (1.0, 1.0), None
    tex_name = mat.get("texture") or ""
    us = mat.get("uv_scale_inferred") or [1.0, 1.0]
    rgba = char["tex_rgba"].get(tex_name)
    return tex_name, (float(us[0]), float(us[1])), rgba


def mesh_world_cols(mesh_obj):
    tf = mesh_obj["transform"]
    cols = [float(x) for col in tf["world"]["columns"] for x in col]
    if all(v == 0.0 for v in cols):
        cols = [float(x) for col in tf["local"]["columns"] for x in col]
    return cols


def rigid_world(char, trans, worlds, name, seen=()):
    """World matrix of an unskinned mesh: parent world * local.  The
    cached world matrix in the file is stale for many bone-parented
    meshes (eyes, glasses, boots, bracelets), so it is not used."""
    mo = char["meshes"][name]["obj"]
    L = m4_from_cols([float(x) for col in mo["transform"]["local"]["columns"]
                      for x in col])
    par = mo.get("parent") or ""
    if par in trans:
        return m4_mul(worlds[par], L)
    if par in char["meshes"] and par != name and par not in seen:
        return m4_mul(rigid_world(char, trans, worlds, par, seen + (name,)),
                      L)
    return L


def surface(char, mesh_obj):
    """(uv_scale, rgba, env_mapped) with the material colour applied:
    it tints textured meshes and is the whole surface of untextured
    ones."""
    _name, uv_scale, rgba = mesh_tex(char, mesh_obj)
    mat = char["mats"].get(mesh_obj.get("material") or "")
    if mat is None:
        return uv_scale, rgba, False
    tint = [min(1.0, max(0.0, float(c)))
            for c in mat.get("color_a_f32_17_32", [1.0] * 4)[:3]]
    hdr = mat.get("header_u32_from_17") or []
    env = len(hdr) > 6 and hdr[6] == 5
    if rgba is None:
        px = bytes([int(c * 255 + 0.5) for c in tint] + [255])
        return uv_scale, (4, 4, px * 16), False
    if min(tint) < 0.999:
        w, h, data = rgba
        data = bytearray(data)
        for ch in range(3):
            lut = bytes(int(v * tint[ch] + 0.5) for v in range(256))
            data[ch::4] = bytes(data[ch::4]).translate(lut)
        rgba = (w, h, bytes(data))
    return uv_scale, rgba, env


def env_uvs(verts, world):
    """Sphere-map UVs from the bind-space normals (GS env texgen)."""
    out = []
    for v in verts:
        n = [sum(world[r][c] * v[3 + c] for c in range(3)) for r in range(3)]
        ln = math.sqrt(sum(c * c for c in n)) or 1.0
        out.append(list(v[:10]) + [0.5 + 0.49 * n[0] / ln,
                                   0.5 - 0.49 * n[2] / ln] + list(v[12:]))
    return out


# ---------------------------------------------------------------- clips
def set_hand_variant(enter_script):
    m = re.search(r"set_hand'\s+'(\w+)'", enter_script or "")
    if not m:
        m = re.search(r"set_hand\s+(\w+)", enter_script or "")
    if not m:
        return HAND_NONE
    return HAND_BY_NAME.get(m.group(1), HAND_NONE)


def bake_clip(clip, key_fps=BAKE_FPS):
    """Merged, resampled tracks for one CharClipSamples dict.

    Returns (tracks, beats, authored_bps, hand_variant) where each
    track is {"bone": base name, "type": CH_*, "keys": [tuple,...]}.
    bone_facing tracks are dropped (root motion is placement-owned);
    scale tracks (none on this disc) are dropped with a warning via
    the returned stats in the caller.
    """
    full, one = clip["full"], clip["one"]
    beats = clip["end"] - clip["start"]
    bps = clip["fps"] if clip["fps"] > 0 else 1.667
    dur_sec = beats / bps if bps > 0 else 0.0
    nkeys = max(2, int(round(dur_sec * key_fps)) + 1)
    tracks = []
    seen = set()
    for ci, name in enumerate(full["names"]):
        seen.add(name)
        base = milo_char.bone_of_channel(name)
        if base.startswith("bone_facing"):
            continue
        ty = milo_char.channel_type(name)
        if ty == milo_char.CH_SCALE:
            continue
        keys = []
        for k in range(nkeys):
            t = k / (nkeys - 1) if nkeys > 1 else 0.0
            keys.append(_sample_at(full, ci, t))
        tracks.append({"bone": base, "type": ty, "keys": keys})
    for ci, name in enumerate(one["names"]):
        if name in seen:
            continue
        base = milo_char.bone_of_channel(name)
        if base.startswith("bone_facing"):
            continue
        ty = milo_char.channel_type(name)
        if ty == milo_char.CH_SCALE:
            continue
        keys = [_sample_at(one, ci, 0.0)]
        tracks.append({"bone": base, "type": ty, "keys": keys})
    overlaps = set(full["names"]) & set(one["names"])
    for tr in tracks:
        if tr["type"] == milo_char.CH_QUAT:
            _align_quat_keys(tr["keys"])
    return tracks, beats, bps, set_hand_variant(clip["enter"]), overlaps


def _sample_at(s, ci, t):
    if s["count"] == 0:
        return None
    if s["count"] == 1:
        return s["samples"][0][ci]
    x = min(max(t, 0.0), 1.0) * (s["count"] - 1)
    i = int(x)
    if i >= s["count"] - 1:
        return s["samples"][-1][ci]
    f = x - i
    a, b = s["samples"][i][ci], s["samples"][i + 1][ci]
    return tuple(a[k] + (b[k] - a[k]) * f for k in range(len(a)))


def _align_quat_keys(keys):
    prev = None
    for i, q in enumerate(keys):
        n = math.sqrt(sum(c * c for c in q))
        if n < 1e-12:
            q = (0.0, 0.0, 0.0, 1.0)
        else:
            q = tuple(c / n for c in q)
        if prev is not None and sum(a * b for a, b in zip(prev, q)) < 0:
            q = tuple(-c for c in q)
        keys[i] = q
        prev = q


def loop_seam_ok(tracks):
    """True when the last key matches the first closely enough to wrap
    without a visible jump (no track turns > 0.35 rad or moves > 2)."""
    for tr in tracks:
        a, b = tr["keys"][0], tr["keys"][-1]
        if tr["type"] == milo_char.CH_POS:
            if math.dist(a, b) > 2.0:
                return False
        elif tr["type"] == milo_char.CH_QUAT:
            dot = min(1.0, abs(sum(x * y for x, y in zip(a, b))))
            if 2.0 * math.acos(dot) > 0.35:
                return False
        else:
            d = (a[0] - b[0] + math.pi) % (2.0 * math.pi) - math.pi
            if abs(d) > 0.35:
                return False
    return True


def crowd_anim_set(expanded, name):
    """Anim set a crowd model file links to (index into CROWD_SETS)."""
    path = os.path.join(expanded, "char/crowd/og/gen", name + ".milo_ps2")
    with open(path, "rb") as fh:
        stream, _info = milo_ps2_decomp.decompress_outer(fh.read())
    for i, (set_name, *_rest) in enumerate(CROWD_SETS):
        if f"anims/{set_name}.milo".encode() in stream:
            return i
    raise RuntimeError(f"{name}: no crowd anim set link")


def check_crowd_groups(expanded):
    """Every picked clip must be in the original CharClipGroup."""
    for set_name, _prefix, clip_prefix, picks in CROWD_SETS:
        segs, _root = _clip_segments(os.path.join(
            expanded, "char/crowd/anims/gen", set_name + ".milo_ps2"))
        for group, names in zip(CROWD_GROUPS, picks):
            members = milo_char.parse_clip_group(
                segs[("CharClipGroup", group)][0], exact=False)["clips"]
            missing = [n for n in names if clip_prefix + n not in members]
            if missing:
                raise RuntimeError(f"{set_name} {group}: not {missing}")


def pack_track_keys(track):
    """Quantised key bytes for one baked track."""
    out = bytearray()
    if track["type"] == milo_char.CH_POS:
        for k in track["keys"]:
            out += struct.pack("<3f", *k)
    elif track["type"] == milo_char.CH_QUAT:
        for k in track["keys"]:
            for c in k:
                v = int(round(max(-1.0, min(1.0, c)) * 32767.0))
                out += struct.pack("<h", v)
    else:  # rotations
        for k in track["keys"]:
            v = int(round(max(-20.0, min(20.0, k[0])) * 1638.4))
            v = max(-32768, min(32767, v))
            out += struct.pack("<h", v)
    return bytes(out)


# ---------------------------------------------------------------- rigs
class Packer:
    def __init__(self):
        self.names = []          # name strings (deduped)
        self.name_index = {}
        self.tex_records = []    # (w, h, record bytes, has_alpha)
        self.tex_by_hash = {}
        self.tex_memo = {}       # (w, h, source hash, cap) -> result
        self.rigs = []
        self.bones = []          # global bone records
        self.meshes = []         # global mesh records
        self.vert_buf = bytearray()
        self.index_buf = bytearray()
        self.key_buf = bytearray()
        self.remap_buf = bytearray()
        self.bindings = []       # global rig-clip binding records
        self.strands = []        # hair strands of every rig
        self.hair_points = []
        self.stats = {"notes": []}

    def name_id(self, s):
        i = self.name_index.get(s)
        if i is None:
            i = len(self.names)
            self.name_index[s] = i
            self.names.append(s)
        return i

    def tex_id(self, rgba, cap=128):
        """(tex_id, has_alpha) for (w,h,rgba) or (-1, False).
        Textures are box-downscaled to `cap` px (stage characters are
        ~100 screen px tall; the guitarist outfits would otherwise
        dominate the section size)."""
        if rgba is None:
            return -1, False
        w, h, data = rgba
        key = (w, h, hashlib.sha256(bytes(data)).digest(), cap)
        if key not in self.tex_memo:
            self.tex_memo[key] = self._tex_record(w, h, data, cap)
        return self.tex_memo[key]

    def _tex_record(self, w, h, data, cap):
        if max(w, h) > cap:
            w, h, data = build_milo_art._downscale_rgba(w, h, data, cap)
        rec = build_milo_art._record_from_rgba(w, h, data, quantize=True)
        if rec is None:
            raise RuntimeError("texture quantisation failed")
        has_alpha = any(data[i + 3] < 250 for i in range(0, len(data), 4))
        digest = hashlib.sha256(rec).digest()
        tid = self.tex_by_hash.get(digest)
        if tid is None:
            tid = len(self.tex_records)
            self.tex_by_hash[digest] = tid
            self.tex_records.append((w, h, rec, has_alpha))
        return tid, has_alpha

    # -- one mesh into the global buffers -------------------------------
    def add_mesh(self, rig_bone_index, palette_names, offset_mats,
                 verts, indices, weights_list, normals_list,
                 tex_rgba, uv_scale, variant, mesh_name, tex_cap=128):
        """Append verts/indices/mesh record.  palette_names are Trans
        bone names ("" empty); rig_bone_index maps Trans name -> rig
        bone index (or -1).  Returns the global mesh index."""
        tid, has_alpha = self.tex_id(tex_rgba, tex_cap)
        if len([b for b in palette_names if b]) == 1 and palette_names[0]:
            weights_list = [(1.0, 0.0, 0.0, 0.0)] * len(verts)
        vert_start = len(self.vert_buf) // VERTEX_STRIDE
        welded = {}
        remap = []
        for vi, v in enumerate(verts):
            pos = v[0:3]
            nrm = normals_list[vi] if normals_list else v[3:6]
            nq = []
            for c in nrm[:3]:
                c = max(-1.0, min(1.0, float(c)))
                nq.append(int(round(c * 127.0)))
            nq.append(0)
            wts = weights_list[vi]
            wq = [int(round(max(0.0, min(1.0, float(c))) * 255.0))
                  for c in wts]
            while len(wq) < 4:
                wq.append(0)
            rec = (struct.pack("<3f", *[float(x) for x in pos])
                   + struct.pack("<4b", *nq)
                   + struct.pack("<2f", float(v[10]) * uv_scale[0],
                                 float(v[11]) * uv_scale[1])
                   + struct.pack("<4B", *wq[:4]))
            i = welded.get(rec)
            if i is None:
                i = welded[rec] = len(welded)
                self.vert_buf += rec
            remap.append(i)
        index_start = len(self.index_buf) // 2
        if indices and max(indices) >= len(verts):
            raise RuntimeError(f"{mesh_name}: index out of range")
        self.index_buf += struct.pack(f"<{len(indices)}H",
                                      *[remap[i] for i in indices])
        palette = []
        for bn in palette_names:
            palette.append(rig_bone_index.get(bn, -1) if bn else -1)
        while len(palette) < 4:
            palette.append(-1)
        mats = []
        for m in (offset_mats or []):
            mats.append(list(m))
        while len(mats) < 4:
            mats.append([1, 0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0])
        # storage order for a column triple: our mats are flat col lists
        flags = 1 if has_alpha else 0
        self.meshes.append({
            "vert_start": vert_start, "vert_count": len(welded),
            "index_start": index_start, "index_count": len(indices),
            "palette": palette[:4], "offset_mats": mats[:4],
            "tex_id": tid, "flags": flags, "variant": variant,
            "name_idx": self.name_id(mesh_name),
        })
        return len(self.meshes) - 1


def bone_base(trans_name):
    for suf in (".mesh", ".trans"):
        if trans_name.endswith(suf):
            return trans_name[:-len(suf)]
    return trans_name


def build_rig(packer, expanded, role, rig_variant, rig_name, geom_rel,
              lod_group, clip_meshes=None, guitar_trans=None):
    """Build one rig.  clip_meshes: list of dicts
    for rigid prop meshes in a pseudo-root frame (drum kit):
    {char, mesh_name, offset_mat} with palette = pseudo root bone.
    guitar_trans: the guitar file's bones, for a guitarist.
    Returns rig index."""
    char = load_character(expanded, geom_rel)
    trans = dict(char["trans"])
    if guitar_trans:
        for bn in GUITAR_BONES:
            cur = bn
            while cur in guitar_trans and cur not in trans:
                trans[cur] = guitar_trans[cur]
                cur = guitar_trans[cur]["parent"]
    worlds = bind_worlds(trans)
    lod_candidates = [lod_group, "lod1.grp", "outfit0_lod1",
                      "lod0.grp", "outfit0_lod0"]
    mesh_names = []
    for cand in lod_candidates:
        if cand in char["groups"]:
            mesh_names = list(char["groups"][cand])
            break
    # 128px long side for every rig: the originals are 256px, and
    # the old 64px guitarist cap (4x downscale) made faces/outfits
    # muddy at the ~120px-tall on-stage size.  Parity with the
    # other rigs costs only a few hundred KB of palette indices.
    tex_cap = 128
    # filter shadow / fx meshes
    mesh_names = [n for n in mesh_names
                  if not n.lower().startswith("shadow")
                  and "shadow" not in n.lower().split(".")[0]]
    mesh_names = [n for n in mesh_names if n not in HIDDEN_MESHES]
    # Arm twist bones hang beside the limb they skin and are only ever
    # driven by the engine's CharUpperTwist/CharForeTwist solvers.
    # Hang them under that limb so they follow it (zero twist).
    by_low = {n.lower(): n for n in trans}
    for low, name in list(by_low.items()):
        m = re.match(r"bone_([lr])-(upper|fore)twist1\.mesh$", low)
        if not m:
            continue
        limb = by_low.get(f"bone_{m[1]}-{m[2]}arm.mesh")
        if limb:
            trans[name] = dict(
                trans[name], parent=limb,
                local=cols_from_m4(m4_mul(m4_inv(worlds[limb]),
                                          worlds[name])))
    # collect palette bones + closure
    palettes = {}
    resolved = {}
    for mn in mesh_names:
        verts, indices, rem, is_rep = resolve_mesh(char, mn)
        if not verts:
            packer.stats["notes"].append(f"{rig_name}:{mn} no geometry, skipped")
            continue
        resolved[mn] = (verts, indices, rem, is_rep)
        if rem and rem["bones"]:
            palettes[mn] = list(rem["bones"])
    pseudo_root = bool(clip_meshes)
    needed = set()
    for bones in palettes.values():
        for b in bones:
            if b:
                needed.add(b)
    hair = [h for h in char["hair"].values() if h["simulate"]]
    for h in hair:
        for st in h["strands"]:
            needed.update(n for pt in st["points"]
                          for n in (pt["bone"], pt["with"]) if n)
    needed.update(b for b in LOOKUP_BONES if b in trans)
    if guitar_trans:
        needed.update(b for b in GUITAR_BONES if b in trans)
    # Rigid meshes (no skinning remainder palette) attach to their
    # mesh parent bone: that bone must join the closure or the
    # mesh gets an empty palette and its bone-local verts render
    # at the rig origin (the bassist's guitar vanished to his
    # feet this way).  Parents that are the character root (not a
    # Trans) stay palette-less: those verts are already in
    # character space (mic stand, drum seat).
    for mn, (_verts, _idx, rem, _is_rep) in resolved.items():
        if rem and rem["bones"]:
            continue
        pb = char["meshes"][mn]["obj"].get("parent") or ""
        if pb in trans:
            needed.add(pb)
    # ancestor closure
    closure = set()
    stack = list(needed)
    while stack:
        bn = stack.pop()
        if bn in closure or bn not in trans:
            continue
        closure.add(bn)
        p = trans[bn]["parent"]
        if p in trans:
            stack.append(p)
    missing = [b for b in needed if b not in trans]
    if missing:
        packer.stats["notes"].append(
            f"{rig_name}: palette bones missing from Trans: {missing}")
    # topological order (parents first), pseudo root first if present
    ordered = []
    if pseudo_root:
        ordered.append("__root")
    visited = set(ordered)

    def visit(bn):
        if bn in visited or bn not in closure:
            return
        visited.add(bn)
        p = trans[bn]["parent"]
        if p in closure:
            visit(p)
        ordered.append(bn)

    for bn in list(closure):
        visit(bn)
    # deterministic order: sort roots by name then DFS already did;
    # ordered is topological.  Rebuild cleanly:
    ordered = (["__root"] if pseudo_root else [])
    visited = set(ordered)
    for bn in sorted(closure):
        if bn not in visited:
            # visit with parent-first recursion appending after parent
            chain = []
            cur = bn
            while cur in closure and cur not in visited:
                chain.append(cur)
                cur = trans[cur]["parent"]
            for x in reversed(chain):
                visited.add(x)
                ordered.append(x)
    rig_bone_index = {name: i for i, name in enumerate(ordered)}
    bone_start = len(packer.bones)
    for bn in ordered:
        if bn == "__root":
            packer.bones.append({
                "parent": -1, "name_idx": packer.name_id("__root"),
                "local": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]})
            continue
        parent_name = trans[bn]["parent"]
        parent = rig_bone_index.get(parent_name, -1) \
            if parent_name in closure else -1
        packer.bones.append({
            "parent": parent, "name_idx": packer.name_id(bn),
            "local": list(trans[bn]["local"])})
    mesh_start = len(packer.meshes)
    rig_mesh_ids = []
    # bind-posed bounds over body meshes (for height / mic clip)
    bind_zmin = None
    bind_pts = []
    for mn in mesh_names:
        if mn not in resolved or mn == "mic_stand.mesh":
            continue
        verts, indices, rem, is_rep = resolved[mn]
        mo = char["meshes"][mn]["obj"]
        # bind posed position per vert (mesh world applied)
        if rem and rem["bones"]:
            W = m4_from_cols(mesh_world_cols(mo))
        else:
            W = rigid_world(char, trans, worlds, mn)
        for v in verts:
            bind_pts.append(m4_apply(W, v[0:3]))
    if bind_pts:
        zs = [p[2] for p in bind_pts]
        bind_zmin = min(zs)
    for mn in mesh_names:
        if mn not in resolved:
            continue
        verts, indices, rem, is_rep = resolved[mn]
        mo = char["meshes"][mn]["obj"]
        uv_scale, rgba, env = surface(char, mo)
        if env:
            verts = env_uvs(verts, m4_from_cols(mesh_world_cols(mo)))
        hand_var = HAND_NONE
        low = mn.lower()
        # crowd hand variants: hand_L-clap.mesh etc, also R-lighter
        rest = low
        if rest.startswith("hand_"):
            for vname, vid in HAND_BY_NAME.items():
                if f"-{vname}" in rest:
                    hand_var = vid
                    break
        weights = None
        normals = None
        palette = []
        offset_mats = []
        if rem and rem["bones"] and not is_rep:
            palette = list(rem["bones"])
            offset_mats = [list(m) for m in rem["offset_mats"]]
            weights = [tuple(v[6:10]) for v in verts]
        elif rem and rem["bones"] and is_rep:
            # rep geometry: palette from rep owner, offsets recomputed
            palette = list(rem["bones"])
            W = m4_from_cols(mesh_world_cols(mo))
            for bn in palette:
                if bn and bn in worlds:
                    offset_mats.append(
                        cols_from_m4(m4_mul(m4_inv(worlds[bn]), W)))
                else:
                    offset_mats.append([1, 0, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0])
            weights = [tuple(v[6:10]) for v in verts]
        else:
            # rigid mesh: attach to its mesh parent bone if any, else
            # its vertices go straight into character space
            W = rigid_world(char, trans, worlds, mn)
            parent_bone = mo.get("parent") or ""
            if parent_bone in trans and parent_bone in rig_bone_index:
                palette = [parent_bone]
                offset_mats = [cols_from_m4(
                    m4_mul(m4_inv(worlds[parent_bone]), W))]
            else:
                palette = []
                verts = [list(m4_apply(W, v[0:3]))
                         + [sum(W[r][c] * v[3 + c] for c in range(3))
                            for r in range(3)]
                         + list(v[6:]) for v in verts]
            weights = [(1.0, 0.0, 0.0, 0.0)] * len(verts)
        use_verts, use_indices, use_orig = verts, indices, None
        if mn == "mic_stand.mesh" and bind_zmin is not None:
            use_verts, use_indices, use_orig = _clip_mesh_z(
                verts, indices,
                rigid_world(char, trans, worlds, mn) if palette
                else m4_translate(0.0, 0.0, 0.0), bind_zmin + 0.3)
            if not use_indices:
                continue
            weights = [weights[i] for i in use_orig]
        mid = packer.add_mesh(rig_bone_index, palette, offset_mats,
                              use_verts, use_indices, weights, normals,
                              rgba, uv_scale, hand_var, mn,
                              tex_cap)
        rig_mesh_ids.append(mid)
        # set_hand lighter shows hand_L-clap with hand_R-lighter.
        if mn == "hand_L-clap.mesh":
            packer.meshes.append(dict(packer.meshes[mid],
                                      variant=HAND_LIGHTER))
    # rigid prop meshes (drum kit) under pseudo root
    if clip_meshes:
        for em in clip_meshes:
            pchar = em["char"]
            pmo = pchar["meshes"][em["mesh_name"]]["obj"]
            uv_scale, rgba, _env = surface(pchar, pmo)
            verts = pmo["_verts"]
            weights = [(1.0, 0.0, 0.0, 0.0)] * len(verts)
            mid = packer.add_mesh(
                rig_bone_index, ["__root"], [list(em["offset_mat"])],
                verts, pmo["_indices_full"], weights, None, rgba,
                uv_scale, HAND_NONE, em["mesh_name"])
            rig_mesh_ids.append(mid)
    # height from bind-posed body verts
    height = 0.0
    min_z = 0.0
    if bind_pts:
        zs = [p[2] for p in bind_pts]
        min_z = min(zs)
        height = max(zs) - min(zs)
    rig = {
        "role": role, "variant": rig_variant, "name": rig_name,
        "bone_start": bone_start, "bone_count": len(ordered),
        "mesh_start": mesh_start,
        "mesh_count": len(packer.meshes) - mesh_start,
        "height": height, "min_z": min_z,
        "bone_names": ordered, "strand_start": len(packer.strands),
    }
    for h in hair:
        for st in h["strands"]:
            points = [p for p in st["points"] if p["bone"] in trans]
            if not points or not chain_ok(trans, points):
                packer.stats["notes"].append(
                    f"{rig_name}: hair strand {st['root']} skipped")
                continue
            packer.strands.append({
                "point_start": len(packer.hair_points),
                "point_count": len(points),
                "parent": rig_bone_index.get(
                    trans[points[0]["bone"]]["parent"], -1),
                "coeffs": h["coeffs"], "root_mat": st["root_mat"]})
            packer.hair_points += [
                {"bone": rig_bone_index[p["bone"]], "length": p["length"],
                 "collide": p["collide"] if p["with"] in rig_bone_index else 0xffffffff,
                 "with": rig_bone_index.get(p["with"], -1),
                 "radius": p["radius"], "align": p["align"]} for p in points]
    rig["strand_count"] = len(packer.strands) - rig["strand_start"]
    points = sum(st["point_count"]
                 for st in packer.strands[rig["strand_start"]:])
    if points > HAIR_MAX_POINTS:
        raise RuntimeError(f"{rig_name}: {points} hair points")
    packer.rigs.append(rig)
    return len(packer.rigs) - 1, char


def build_kit(packer, expanded, venue, name):
    """A drum kit as its own rig with one root bone.  The kit is authored
    around the drummer's origin (the engine parents both to the drummer's
    mark), so no alignment is needed."""
    kit = load_character(expanded, f"char/og/drums/gen/{name}.milo_ps2")
    worlds = bind_worlds(kit["trans"])
    bone_start = len(packer.bones)
    packer.bones.append({
        "parent": -1, "name_idx": packer.name_id("__root"),
        "local": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]})
    mesh_start = len(packer.meshes)
    for mn, info in kit["meshes"].items():
        mo = info["obj"]
        if mn.lower().startswith("shadow") or not mo["_verts"]:
            continue
        uv_scale, rgba, env = surface(kit, mo)
        W = rigid_world(kit, kit["trans"], worlds, mn)
        verts = env_uvs(mo["_verts"], W) if env else mo["_verts"]
        packer.add_mesh(
            {"__root": 0}, ["__root"], [cols_from_m4(W)], verts,
            mo["_indices_full"], [(1.0, 0.0, 0.0, 0.0)] * len(verts), None,
            rgba, uv_scale, HAND_NONE, mn)
    packer.rigs.append({
        "role": ROLE_KIT, "variant": venue, "name": name,
        "bone_start": bone_start, "bone_count": 1, "mesh_start": mesh_start,
        "mesh_count": len(packer.meshes) - mesh_start,
        "height": 0.0, "min_z": 0.0, "bone_names": ["__root"],
        "strand_start": len(packer.strands), "strand_count": 0})


def chain_ok(trans, points):
    """The solver walks a strand from its root to its tip."""
    return all(trans[b["bone"]]["parent"] == a["bone"]
               for a, b in zip(points, points[1:]))


def _clip_mesh_z(verts, indices, mesh_world, zmin):
    """Drop faces whose bind-posed verts are all below zmin; remap.
    Returns (used_verts, new_indices, used_original_indices)."""
    posed_z = [m4_apply(mesh_world, v[0:3])[2] for v in verts]
    keep_faces = []
    for fi in range(0, len(indices) - 2, 3):
        tri = indices[fi:fi + 3]
        if max(posed_z[i] for i in tri) >= zmin:
            keep_faces.append(tri)
    used = []
    orig = []
    remap = {}
    for tri in keep_faces:
        for i in tri:
            if i not in remap:
                remap[i] = len(used)
                orig.append(i)
                used.append(verts[i])
    new_idx = []
    for tri in keep_faces:
        new_idx.extend(remap[i] for i in tri)
    return used, new_idx, orig


# ---------------------------------------------------------------- packing
def parse_const(path, name):
    m = re.search(rf'pub const {name}: u\w+ = (\d+)', open(path).read())
    if not m:
        raise RuntimeError(f'missing {name} in {path}')
    return int(m.group(1))


def add_clips(packer, expanded, specs, rig_clips):
    """Bake the clips of `specs` and bind them to every rig by role."""
    # --- clips
    clips = []
    tracks_all = []
    for cid, (cname, rel, clip_name) in enumerate(specs):
        clip = load_clip(expanded, rel, clip_name)
        tracks, beats, bps, hand, overlaps = bake_clip(
            clip, CROWD_BAKE_FPS if cname.startswith("crowd_") else BAKE_FPS)
        if overlaps:
            packer.stats["notes"].append(
                f"clip {cname}: full/one channel overlap {sorted(overlaps)}")
        track_start = len(tracks_all)
        for tr in tracks:
            data = pack_track_keys(tr)
            off = len(packer.key_buf)
            packer.key_buf += data
            tracks_all.append({
                "bone_name_idx": packer.name_id(tr["bone"]),
                "bone": tr["bone"], "type": tr["type"],
                "data_off": off, "key_count": len(tr["keys"]),
            })
        clips.append({
            "name": cname, "beats": beats, "bps": bps,
            "track_start": track_start, "track_count": len(tracks),
            "hand": hand, "loops": loop_seam_ok(tracks),
            "ik": clip["flags"] >> 22 & 3,
        })
    # --- rig-clip bindings (remaps by bone base name)
    for rig_idx, rig in enumerate(packer.rigs):
        by_base = {}
        for i, bn in enumerate(rig["bone_names"]):
            by_base.setdefault(bone_base(bn), i)
        for cid in rig_clips[rig["role"]]:
            clip = clips[cid]
            remap_off = len(packer.remap_buf)
            vals = []
            for ti in range(clip["track_start"],
                            clip["track_start"] + clip["track_count"]):
                base = tracks_all[ti]["bone"]
                vals.append(by_base.get(base, -1))
            packer.remap_buf += struct.pack(f"<{len(vals)}h", *vals)
            packer.bindings.append({
                "rig": rig_idx, "clip": cid,
                "track_count": clip["track_count"],
                "remap_off": remap_off})
    packer.stats["clips"] = clips
    packer.stats["tracks"] = tracks_all


def collect(expanded):
    packer = Packer()
    # --- guitarist rigs.  Their guitar bones come from the Les Paul
    # file and are replaced at run time by the guitar being played.
    guitar_trans = load_character(
        expanded, "char/og/guitars/gen/lespaull.milo_ps2")["trans"]
    for status_idx, folder in sorted(GTR_OUTFITS.items()):
        rel = f"char/{folder}/og/gen/{folder}.milo_ps2"
        build_rig(packer, expanded, ROLE_GUITARIST, status_idx,
                  f"gtr_{folder}", rel, "lod1.grp",
                  guitar_trans=guitar_trans)
    # --- bassist
    build_rig(packer, expanded, ROLE_BASSIST, 0, "bassist",
              "char/metal_bass/og/gen/metal_bass.milo_ps2", "lod1.grp")
    # --- drummer, then the kits
    build_rig(packer, expanded, ROLE_DRUMMER, 0, "drummer",
              "char/metal_drummer/og/gen/metal_drummer.milo_ps2", "lod1.grp")
    for venue, kit in enumerate(DRUM_KITS):
        build_kit(packer, expanded, venue, f"dw_{kit}_drums")
    # --- crowd (the models only carry one level of detail)
    for sex, num in CROWD_MODELS:
        role = ROLE_CROWD_MALE if sex == "male" else ROLE_CROWD_FEMALE
        name = f"crowd_{sex}{num:02d}"
        build_rig(packer, expanded, role, num - 1, name,
                  f"char/crowd/og/gen/{name}.milo_ps2", "lod0.grp")

    add_clips(packer, expanded, CLIP_SPECS, RIG_CLIPS)
    check_crowd_groups(expanded)
    packer.stats["crowd_sets"] = {
        f"crowd_{sex}{num:02d}": crowd_anim_set(expanded,
                                                f"crowd_{sex}{num:02d}")
        for sex, num in CROWD_MODELS}
    return packer


def pack_section(packer):
    rigs = packer.rigs
    bones = packer.bones
    meshes = packer.meshes
    texs = packer.tex_records
    clips = packer.stats["clips"]
    tracks = packer.stats["tracks"]
    bindings = packer.bindings

    name_off = HEADER_BYTES
    # name table: count u32, then (off,len) u32 pairs, then blob
    name_table_off = name_off + 4
    blob_off = name_table_off + 8 * len(packer.names)
    cur = blob_off
    name_entries = []
    blob = bytearray()
    for nm in packer.names:
        b = nm.encode("latin1")
        name_entries.append((cur, len(b)))
        blob += b
        cur += len(b)
    rig_off = blob_off + len(blob)
    # align 8
    rig_off = (rig_off + 7) & ~7
    bone_off = rig_off + RIG_STRIDE * len(rigs)
    mesh_off = bone_off + BONE_STRIDE * len(bones)
    tex_off = mesh_off + MESH_STRIDE * len(meshes)
    clip_off = tex_off + TEXREC_STRIDE * len(texs)
    track_off = clip_off + CLIP_STRIDE * len(clips)
    bind_off = track_off + TRACK_STRIDE * len(tracks)
    remap_off = bind_off + BIND_STRIDE * len(bindings)
    vert_off = remap_off + len(packer.remap_buf)
    vert_off = (vert_off + 3) & ~3
    index_off = vert_off + len(packer.vert_buf)
    texdata_off = index_off + len(packer.index_buf)
    keydata_off = texdata_off + sum(len(t[2]) for t in texs)
    strand_off = (keydata_off + len(packer.key_buf) + 3) & ~3
    hair_point_off = strand_off + STRAND_STRIDE * len(packer.strands)
    total = hair_point_off + HAIR_POINT_STRIDE * len(packer.hair_points)

    out = bytearray(total)
    struct.pack_into(
        "<4s27I", out, 0, b"GHCH", VERSION, len(rigs), len(bones),
        len(meshes), len(packer.vert_buf) // VERTEX_STRIDE,
        len(packer.index_buf) // 2, len(texs), len(clips),
        len(tracks), len(packer.names), len(bindings),
        name_table_off, rig_off, bone_off, mesh_off, tex_off,
        clip_off, track_off, bind_off,
        remap_off, vert_off, index_off, texdata_off, keydata_off,
        blob_off, strand_off, hair_point_off)
    out[name_off:name_off + 4] = struct.pack("<I", len(packer.names))
    for i, (off, ln) in enumerate(name_entries):
        struct.pack_into("<II", out, name_table_off + i * 8, off, ln)
    out[blob_off:blob_off + len(blob)] = blob

    # rig-clip binding ranges per rig
    rig_bind_start = {}
    rig_bind_count = {}
    for bi, b in enumerate(bindings):
        rig_bind_start.setdefault(b["rig"], bi)
        rig_bind_count[b["rig"]] = rig_bind_count.get(b["rig"], 0) + 1
    for ri, rig in enumerate(rigs):
        o = rig_off + ri * RIG_STRIDE
        struct.pack_into(
            "<IIiiIIII", out, o, rig["role"], rig["variant"],
            rig["bone_start"], rig["bone_count"],
            rig["mesh_start"], rig["mesh_count"],
            packer.name_id(rig["name"]),
            rig_bind_start.get(ri, 0))
        struct.pack_into("<II", out, o + 32,
                         rig_bind_count.get(ri, 0), 0)
        struct.pack_into("<2f2I", out, o + 40, rig["height"], rig["min_z"],
                         rig["strand_start"], rig["strand_count"])
    for bi, bone in enumerate(bones):
        o = bone_off + bi * BONE_STRIDE
        struct.pack_into("<iI", out, o, bone["parent"],
                         bone["name_idx"])
        struct.pack_into("<12f", out, o + 8, *bone["local"])
    for mi, m in enumerate(meshes):
        o = mesh_off + mi * MESH_STRIDE
        struct.pack_into("<IIII", out, o, m["vert_start"],
                         m["vert_count"], m["index_start"],
                         m["index_count"])
        struct.pack_into("<4i", out, o + 16, *m["palette"])
        for si, mat in enumerate(m["offset_mats"]):
            struct.pack_into("<12f", out, o + 32 + si * 48, *mat)
        struct.pack_into("<iIII", out, o + 224, m["tex_id"], m["flags"],
                         m["variant"], m["name_idx"])
    # textures
    tex_cur = texdata_off
    for ti, (w, h, rec, has_alpha) in enumerate(texs):
        o = tex_off + ti * TEXREC_STRIDE
        struct.pack_into("<IIII", out, o, tex_cur, w, h, len(rec))
        out[tex_cur:tex_cur + len(rec)] = rec
        tex_cur += len(rec)
    # clips + tracks (track data offsets are key-blob relative ->
    # convert to section-relative)
    for ci, c in enumerate(clips):
        o = clip_off + ci * CLIP_STRIDE
        struct.pack_into("<II", out, o, packer.name_id(c["name"]),
                         c["track_start"])
        struct.pack_into("<II", out, o + 8, c["track_count"], c["hand"])
        struct.pack_into("<2fI", out, o + 16, c["beats"], c["bps"], c["ik"])
    for ti, t in enumerate(tracks):
        o = track_off + ti * TRACK_STRIDE
        struct.pack_into("<IIII", out, o, t["bone_name_idx"], t["type"],
                         keydata_off + t["data_off"], t["key_count"])
    for bi, b in enumerate(bindings):
        o = bind_off + bi * BIND_STRIDE
        struct.pack_into("<IIII", out, o, b["clip"], b["track_count"],
                         remap_off + b["remap_off"], 0)
    for si, st in enumerate(packer.strands):
        struct.pack_into("<IIi6f9f", out, strand_off + si * STRAND_STRIDE,
                         st["point_start"], st["point_count"], st["parent"],
                         *st["coeffs"], *st["root_mat"])
    for pi, p in enumerate(packer.hair_points):
        struct.pack_into("<ifIiff", out,
                         hair_point_off + pi * HAIR_POINT_STRIDE,
                         p["bone"], p["length"], p["collide"], p["with"],
                         p["radius"], p["align"])
    out[remap_off:remap_off + len(packer.remap_buf)] = packer.remap_buf
    out[vert_off:vert_off + len(packer.vert_buf)] = packer.vert_buf
    out[index_off:index_off + len(packer.index_buf)] = packer.index_buf
    out[keydata_off:keydata_off + len(packer.key_buf)] = packer.key_buf
    offsets = {
        "name_table_off": name_table_off, "rig_off": rig_off,
        "bone_off": bone_off, "mesh_off": mesh_off, "tex_off": tex_off,
        "clip_off": clip_off, "track_off": track_off,
        "bind_off": bind_off, "remap_off": remap_off,
        "vert_off": vert_off, "index_off": index_off,
        "texdata_off": texdata_off, "keydata_off": keydata_off,
        "blob_off": blob_off, "strand_off": strand_off,
        "hair_point_off": hair_point_off,
    }
    return bytes(out), offsets


def _fmt_str_array(lines, name, vals):
    lines.append(f'pub const {name}: [str; {len(vals)}] = [')
    for v in vals:
        esc = v.replace('\\', '\\\\').replace('"', '\\"')
        lines.append(f'    "{esc}"')
    lines.append(']')


def crowd_meta(packer):
    lines = []
    clips = packer.stats["clips"]
    lines.append('// Per clip: length in beats, and 1 when the last pose meets the')
    lines.append('// first (safe to wrap; otherwise ping-pong or play once).')
    lines.append(f'pub const CLIP_BEATS: [f32; {len(clips)}] = [')
    lines += [f'    {c["beats"]:.3f}' for c in clips]
    lines.append(']')
    lines.append(f'pub const CLIP_LOOPS: [u8; {len(clips)}] = [')
    lines += [f'    {int(c["loops"])}' for c in clips]
    lines.append(']')
    names = [f"crowd_{sex}{num:02d}" for sex, num in CROWD_MODELS]
    sets = [packer.stats["crowd_sets"][n] for n in names]
    lines.append('// CharClipGroup tables.  Model order is CROWD_MODEL_NAMES')
    lines.append('// (male01..06, female01..05), group order is bad=0, ok=1,')
    lines.append('// great=2, idle=3, lighter_slow=4, lighter_fast=5.  Row')
    lines.append('// r = model * CROWD_GROUP_COUNT + group holds')
    lines.append('// CROWD_CLIP_COUNT[r] clip ids at')
    lines.append('// CROWD_CLIPS[r * CROWD_CLIP_STRIDE + i].')
    lines.append(f'pub const CROWD_MODEL_COUNT: u64 = {len(names)}u64')
    lines.append(f'pub const CROWD_GROUP_COUNT: u64 = {len(CROWD_GROUPS)}u64')
    lines.append(f'pub const CROWD_CLIP_STRIDE: u64 = {CROWD_PICKS}u64')
    _fmt_str_array(lines, 'CROWD_MODEL_NAMES', names)
    _fmt_str_array(lines, 'CROWD_ANIM_SET_NAMES',
                   [c[0] for c in CROWD_SETS])
    lines.append('// Anim set each model file links to (CROWD_ANIM_SET_NAMES).')
    lines.append(f'pub const CROWD_MODEL_ANIM_SET: [u8; {len(sets)}] = [')
    lines += [f'    {v}' for v in sets]
    lines.append(']')
    rows = [CROWD_SET_CLIPS[st][g] for st in sets
            for g in range(len(CROWD_GROUPS))]
    lines.append(f'pub const CROWD_CLIP_COUNT: [u32; {len(rows)}] = [')
    lines += [f'    {len(r)}' for r in rows]
    lines.append(']')
    flat = [v for r in rows for v in r + [r[0]] * (CROWD_PICKS - len(r))]
    lines.append(f'pub const CROWD_CLIPS: [u32; {len(flat)}] = [')
    lines += [f'    {v}' for v in flat]
    lines.append(']')
    return lines


def write_meta(packer, offsets, file_offset, section_len):
    lines = ['namespace char_art_meta', '']
    lines.append('// Generated by tools/build_char_art.py from the original')
    lines.append('// skinned character rigs + CharClip sets via')
    lines.append('// tools/milo_char.py. Do not edit by hand. See')
    lines.append('// docs/char_clip_format.md for the binary layout.')
    lines.append('')
    lines.append(f'pub const CHAR_ART_BYTES: u64 = {section_len}u64')
    lines.append(f'pub const CHAR_ART_FILE_OFFSET: u64 = {file_offset}u64')
    lines.append(f'pub const VERSION: u64 = {VERSION}u64')
    lines.append(f'pub const HEADER_BYTES: u64 = {HEADER_BYTES}u64')
    lines.append(f'pub const RIG_COUNT: u64 = {len(packer.rigs)}u64')
    lines.append(f'pub const BONE_COUNT: u64 = {len(packer.bones)}u64')
    lines.append(f'pub const MESH_COUNT: u64 = {len(packer.meshes)}u64')
    lines.append(f'pub const VERT_COUNT: u64 = {len(packer.vert_buf)//VERTEX_STRIDE}u64')
    lines.append(f'pub const INDEX_COUNT: u64 = {len(packer.index_buf)//2}u64')
    lines.append(f'pub const TEX_COUNT: u64 = {len(packer.tex_records)}u64')
    lines.append(f'pub const CLIP_COUNT: u64 = {len(packer.stats["clips"])}u64')
    lines.append(f'pub const BIND_COUNT: u64 = {len(packer.bindings)}u64')
    for k in ("rig_off", "bone_off", "mesh_off", "tex_off", "clip_off",
              "track_off", "bind_off", "remap_off", "vert_off",
              "index_off", "texdata_off", "keydata_off",
              "name_table_off", "blob_off", "strand_off",
              "hair_point_off"):
        lines.append(f'pub const {k.upper()}: u64 = {offsets[k]}u64')
    lines.append(f'pub const RIG_STRIDE: u64 = {RIG_STRIDE}u64')
    lines.append(f'pub const BONE_STRIDE: u64 = {BONE_STRIDE}u64')
    lines.append(f'pub const MESH_STRIDE: u64 = {MESH_STRIDE}u64')
    lines.append(f'pub const VERTEX_STRIDE: u64 = {VERTEX_STRIDE}u64')
    lines.append(f'pub const TEXREC_STRIDE: u64 = {TEXREC_STRIDE}u64')
    lines.append(f'pub const CLIP_STRIDE: u64 = {CLIP_STRIDE}u64')
    lines.append(f'pub const TRACK_STRIDE: u64 = {TRACK_STRIDE}u64')
    lines.append(f'pub const BIND_STRIDE: u64 = {BIND_STRIDE}u64')
    lines.append(f'pub const STRAND_STRIDE: u64 = {STRAND_STRIDE}u64')
    lines.append(f'pub const HAIR_POINT_STRIDE: u64 = {HAIR_POINT_STRIDE}u64')
    lines.append(f'pub const NAME_COUNT: u64 = {len(packer.names)}u64')
    _fmt_str_array(lines, 'RIG_NAMES', [r["name"] for r in packer.rigs])
    _fmt_str_array(lines, 'CLIP_NAMES',
                   [c["name"] for c in packer.stats["clips"]])
    for cname, cid in CLIP_ID.items():
        lines.append(f'pub const CLIP_{cname.upper()}: u32 = {cid}u32')
    lines += crowd_meta(packer)
    path = os.path.join(PORT, 'src/char_art_meta.blood')
    with open(path, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    return section_len


def _check_state_size(total):
    src_path = os.path.join(PORT, 'src/state.blood')
    m = re.search(r'char_art: \[u8; (\d+)\]', open(src_path).read())
    if not m:
        raise RuntimeError('Game.char_art not found in port/src/state.blood; '
                           'append pub char_art: [u8; N] there first')
    if int(m.group(1)) != total:
        raise RuntimeError(
            f'Game.char_art holds {m.group(1)} bytes but the packed '
            f'char_art section is {total}; update state.blood to match')


def mesh_art_end():
    meta = os.path.join(PORT, 'src/mesh_art_meta.blood')
    off = parse_const(meta, 'MESH_ART_FILE_OFFSET')
    length = parse_const(meta, 'MESH_ART_BYTES')
    return off + length


def ensure_mesh_prefix():
    """Bytes of ui.bin up to the end of mesh_art (rebuilding the
    prefix+milo+font+mesh_art chain via build_mesh_art.main() when
    ui.bin is missing or short, like build_mesh_art itself)."""
    ui_path = os.path.join(PORT, 'assets/ui.bin')
    end = mesh_art_end()
    if not (os.path.isfile(ui_path) and os.path.getsize(ui_path) >= end):
        import build_mesh_art
        build_mesh_art.main()
        end = mesh_art_end()
    with open(ui_path, 'rb') as fh:
        data = fh.read(end)
    if data[:4] != b'GHUI':
        raise RuntimeError(f'{ui_path} does not start with GHUI header')
    return data, end


def main():
    expanded = bui.find_expanded()
    packer = collect(expanded)
    section, offsets = pack_section(packer)
    _check_state_size(len(section))
    prefix, file_offset = ensure_mesh_prefix()
    write_meta(packer, offsets, file_offset, len(section))
    out = prefix + section
    for rel in ('assets/ui.bin', 'web/data/ui.bin'):
        dest = os.path.join(PORT, *rel.split('/'))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, 'wb') as fh:
            fh.write(out)
    print('char_art', len(section), 'bytes,', len(packer.rigs), 'rigs,',
          len(packer.bones), 'bones,', len(packer.meshes), 'meshes,',
          len(packer.vert_buf) // VERTEX_STRIDE, 'verts,',
          len(packer.index_buf) // 2, 'indices,',
          len(packer.tex_records), 'textures,',
          len(packer.stats["clips"]), 'clips')
    for note in packer.stats["notes"]:
        print(' note:', note)


if __name__ == '__main__':
    main()
