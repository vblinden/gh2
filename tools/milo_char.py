#!/usr/bin/env python3
"""Decode Harmonix PS2 character rigs: Trans bones, CharBone entries,
CharClipSamples/CharClipGroup/CharClipFilter clip sets, and the skinned
Mesh strip/group remainder (bone palettes + offset matrices + PS2
per-group strip blocks).

Builds on tools/milo_ps2_decomp.py (container/TOC/Textures) and
tools/milo_scene.py (Mesh rev28 main vertex/index buffers, Mat rev27,
Group child lists).  This module adds the character-only record types
and the Mesh remainder section that build_mesh_art.py drops.

Layouts (all offsets from segment start; segments are TOC-ordered and
terminated by 0xDEADDEAD, see tools/milo_scene.py split_segments):

Trans (character geometry files, TOC type "Trans", e.g. bone_pelvis.mesh)
  +0  u32 9 (class/transform revision), Object base fields
      (u32 0, empty string, u8 0) -- 13 bytes total including the rev,
      i.e. the rev word doubles as the transform-block revision, so
      the 24 floats follow directly (no second rev9 word)
  +13 f32[24] local matrix (cols X,Y,Z,T) then world matrix (cached)
  tail: 2 f32 (0), u8 (0), string parent name ("bone_spine.mesh",
      or the character/root name for roots)

CharBone (clip-set files, TOC type "CharBone", e.g. bone_pelvis.trans)
  +0  u32 rev=2, Object base (u32 0, empty string, u8 0) = 13 bytes
  +13 Transform block rev9: u32 9, f32[24] local+world, 2 f32, u8
  +122 string parent CharBone name ("bone_spine.trans", "" for root)
  +.. u8 position_flag, u8 scale_flag, u32 rotation_type, u32 delta_type
      (rotation_type is a CharBonesSamples channel type: 2=quat,
      5=rotz, 9=none; delta_type 9=none on this disc)
  The CharBone local/world matrices are the clip set's reference
  skeleton; the character's own Trans locals (geometry file) are the
  bind locals used for skinning (see docs/char_clip_format.md).

CharClipSamples (clip-set files, rev 10 on PS2)
  CharClip (rev 5):
    u32 rev=10 (class), u32 clip_rev=5, Object header (u32, string, u8)
    f32 start_frame, f32 end_frame, f32 frames_per_sec
        (beat clips: frames are beats and frames_per_sec is beats/sec
         at the authored tempo, ~1.667; realtime clips: fps)
    u32 flags, u32 play_flags, f32 blend_width, f32 range, u8 relative
    u32 transition_count; per transition: string dest_clip,
        u32 node_count, node_count x (f32 frame_in_this, f32 frame_in_dest)
    string enter_event, string exit_event (script text or "")
    u32 event_count; per event: f32 frame, string script
  Three CharBonesSamples sets, in order: full, one, third.
  Headers are read for all three sets first, then the sample data
  for all three sets (in the same order):
    CharBonesSamples header:
      u32 channel_count n; n x string channel name ("bone_x.pos" /
        ".quat" / ".rotx" ...; sorted by type: pos, scale, quat,
        rotx, roty, rotz, drotx, droty, drotz)
      u32[10] offsets (first channel index of each type above;
        offsets[9] == n)
      u32 compression (1 on this disc), u32 sample_count
    CharBonesSamples data (per sample, per channel in header order):
      pos/scale: 3 x f32 (always uncompressed)
      quat: compression ? 4 x s16 (value / 32767) : 4 x f32
      rotx/y/z and deltas: compression ? 1 x s16 (value / 1638.4 rad)
                               : 1 x f32
  The record ends exactly at the segment end [proven for every
  CharClipSamples in the character clip sets used by
  tools/build_char_art.py].

CharClipGroup (rev 1): Object header, u32 clip_count, clip name strings,
  u32 tail (0 or 0xcdcdcdcd uninitialised).
CharClipFilter: Object header only (9-byte record on this disc).

Mesh remainder (after the main u16 index buffer of a Mesh rev28):
  u32 group_count
  u8[group_count] faces per group (consecutive faces of the main
    index buffer, in order; sums to face_count)
  string bone0; if non-empty (skinned mesh):
    string bone1, bone2, bone3 (palette slots 1..3, "" padded)
    4 x 12 f32 bone offset matrices (column-major X,Y,Z,T, same
      layout as transform matrices):
        offset_i = inverse(bind_world(bone_i)) * mesh_world
      [proven against the Trans bind hierarchy of every packed
       character mesh; skinning is posed = sum_i w_i * (pose_world_i
       * offset_i) * v with w_i the vertex colour slots 0..3]
  PS2 per-group strip blocks, one per group in order:
    u32 n_ints, u32 n_shorts, n_ints x u32, n_shorts x u16
    (triangle-strip indices for the PS2 renderer; the main index
     buffer carries the same triangles partitioned by group, which
     is what the offline bake uses)
  The remainder ends exactly at the segment end [proven for all
  character meshes packed by tools/build_char_art.py].

Pose semantics (CharServoBone PoseMeshes):
  bone local = bind local (character Trans), then per channel:
    pos   -> local translation replaced
    quat  -> local rotation replaced (normalised quaternion)
    rotx/y/z -> local rotation replaced by single-axis rotation
    scale -> row lengths rescaled (none on this disc)
  Channels come from the clip's "one" set (single static sample) and
  "full" set (sampled over the clip); on this disc the two sets'
  channel names are disjoint per clip (verified by the builder), so
  merging full-over-one per channel is exact.  World matrices compose
  parent chain: world = parent_world * local.  See
  docs/char_clip_format.md for the full investigation and the
  quaternion/axis conventions used by the bake.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from milo_ps2_decomp import decompress_outer, parse_root_dir  # noqa: E402
import milo_scene  # noqa: E402

# CharBonesSamples channel types (CharBones::Type).
CH_POS = 0
CH_SCALE = 1
CH_QUAT = 2
CH_ROTX = 3
CH_ROTY = 4
CH_ROTZ = 5
CH_DROTX = 6
CH_DROTY = 7
CH_DROTZ = 8
CH_NONE = 9

QUAT_SCALE = 32767.0
ROT_SCALE = 1638.4


def channel_type(name):
    """Type of a "bone_x.<suffix>" channel name."""
    dot = name.rfind(".")
    if dot < 0:
        return CH_NONE
    suf = name[dot + 1:]
    return {
        "pos": CH_POS, "scale": CH_SCALE, "quat": CH_QUAT,
        "rotx": CH_ROTX, "roty": CH_ROTY, "rotz": CH_ROTZ,
        "drotx": CH_DROTX, "droty": CH_DROTY, "drotz": CH_DROTZ,
    }.get(suf, CH_NONE)


def bone_of_channel(name):
    dot = name.rfind(".")
    return name[:dot] if dot >= 0 else name


class _R:
    """Little-endian cursor over a segment (Reader without warnings)."""

    def __init__(self, data, pos=0):
        self.d = data
        self.o = pos

    def u32(self):
        v, = struct.unpack_from("<I", self.d, self.o)
        self.o += 4
        return v

    def i16(self):
        v, = struct.unpack_from("<h", self.d, self.o)
        self.o += 2
        return v

    def u8(self):
        v = self.d[self.o]
        self.o += 1
        return v

    def f32(self):
        v, = struct.unpack_from("<f", self.d, self.o)
        self.o += 4
        return v

    def string(self):
        n = self.u32()
        s = self.d[self.o:self.o + n].decode("latin1")
        self.o += n
        return s

    def floats(self, n):
        vals = [self.f32() for _ in range(n)]
        return vals

    def header(self):
        """Object header: u32, string, u8 bool."""
        return (self.u32(), self.string(), self.u8())

    def remaining(self):
        return len(self.d) - self.o


DEADDEAD = b"\xad\xde\xad\xde"


def _remainder_end(rem):
    """Bytes consumed by a Mesh strip/group remainder (see
    parse_mesh_remainder), or None if it does not parse cleanly."""
    try:
        r = _R(rem)
        ng = r.u32()
        if ng > 10000:
            return None
        for _ in range(ng):
            r.u8()
        bone0 = r.string()
        if bone0:
            r.string()
            r.string()
            r.string()
            r.floats(48)
        for _ in range(ng):
            n_ints = r.u32()
            n_shorts = r.u32()
            if n_ints > 100000 or n_shorts > 1000000:
                return None
            r.o += 4 * n_ints + 2 * n_shorts
            if r.o > len(rem):
                return None
        return r.o
    except Exception:
        return None


def _segment_end(stream, start, typ, name):
    """End offset (before the DEADDEAD terminator) of the segment at
    `start`, computed structurally for the types whose bodies can
    contain the 0xDEADDEAD byte pattern in float data (Mesh strip
    matrices do -- e.g. char/classic classic.61.mesh -- which makes
    the naive next-DEADDEAD search truncate the segment and desync
    every following object).  Returns None to fall back to the
    DEADDEAD search."""
    try:
        if typ == "Tex":
            rec = milo_scene._try_parse_texture(stream, start - 4) \
                or milo_scene.manual_tex_rec(stream, start)
            if rec is not None:
                return rec["end"]
            return None
        if typ == "Mesh":
            w = []
            _mo, rd = milo_scene.parse_mesh(stream[start:], w, name)
            rem_end = _remainder_end(stream[start + rd.pos:])
            if rem_end is None:
                return None
            return start + rd.pos + rem_end
        if typ == "Trans":
            parse_trans(stream[start:], exact=False)
            return start + parse_trans(stream[start:], exact=False)["_consumed"]
        if typ == "CharBone":
            return start + parse_charbone(
                stream[start:], exact=False)["_consumed"]
        if typ == "CharClipSamples":
            return start + parse_clip_samples_full(
                stream[start:], exact=False)["_consumed"]
        if typ == "CharClipGroup":
            return start + parse_clip_group(
                stream[start:], exact=False)["_consumed"]
        if typ == "CharClipFilter":
            return start + parse_clip_filter(
                stream[start:], exact=False)["_consumed"]
        if typ == "Mat":
            # fixed layout: tex string at +97, 48-byte tail
            if start + 101 <= len(stream):
                tl, = struct.unpack_from("<I", stream, start + 97)
                end = start + 101 + tl + 48
                if end + 4 <= len(stream) and \
                        stream[end:end + 4] == DEADDEAD:
                    return end
            return None
    except Exception:
        return None
    return None


def load_segments(path):
    """(segments by (type, name) with duplicates kept as lists, root).

    Length-aware segment walk in TOC order (see _segment_end):
    Tex/Mesh/Trans/CharBone/CharClip* segments are measured by
    parsing their bodies, so a 0xDEADDEAD byte pattern inside float
    data cannot desync the walk.  Other types fall back to the
    DEADDEAD search from the (in-sync) segment start."""
    stream, _info = decompress_outer(open(path, "rb").read())
    root = parse_root_dir(stream)
    end0 = stream.find(DEADDEAD, root["toc_end"])
    if end0 < 0:
        raise ValueError(f"{path}: root segment terminator not found")
    pos = end0 + 4
    out = {}
    for typ, name in root["toc"]:
        start = pos
        end = _segment_end(stream, start, typ, name)
        if end is None or end > len(stream):
            end = stream.find(DEADDEAD, start)
            if end < 0:
                end = len(stream)
        seg = stream[start:end]
        out.setdefault((typ, name), []).append(seg)
        pos = end + 4 if stream[end:end + 4] == DEADDEAD else end
    return out, root


def parse_trans(seg, exact=True):
    """Trans object -> {local[12], world[12], parent}."""
    r = _R(seg)
    rev = r.u32()
    if rev != 9:
        raise ValueError(f"Trans rev {rev} (expected 9)")
    r.u32()
    r.string()
    r.u8()
    vals = r.floats(24)
    r.floats(2)
    r.u8()
    parent = r.string()
    if exact and r.remaining() != 0:
        raise ValueError(f"Trans trailing {r.remaining()} bytes")
    return {"local": vals[:12], "world": vals[12:], "parent": parent,
            "_consumed": r.o}


def parse_charbone(seg, exact=True):
    """CharBone rev2 -> transform + parent + channel-type flags."""
    r = _R(seg)
    rev = r.u32()
    if rev != 2:
        raise ValueError(f"CharBone rev {rev} (expected 2)")
    r.u32()
    r.string()
    r.u8()
    tf_rev = r.u32()
    if tf_rev != 9:
        raise ValueError(f"CharBone transform rev {tf_rev}")
    vals = r.floats(24)
    r.floats(2)
    r.u8()
    parent = r.string()
    pos_flag = r.u8()
    scale_flag = r.u8()
    rot_type = r.u32()
    delta_type = r.u32()
    if exact and r.remaining() != 0:
        raise ValueError(f"CharBone trailing {r.remaining()} bytes")
    return {"local": vals[:12], "world": vals[12:], "parent": parent,
            "position": pos_flag, "scale": scale_flag,
            "rotation_type": rot_type, "delta_type": delta_type,
            "_consumed": r.o}


def _parse_bones_header(r):
    n = r.u32()
    if n > 10000:
        raise ValueError(f"channel count {n} implausible")
    names = [r.string() for _ in range(n)]
    offs = [r.u32() for _ in range(10)]
    comp = r.u32()
    count = r.u32()
    return {"names": names, "offsets": offs, "compression": comp,
            "count": count}


def _parse_bones_data(r, hdr):
    """Decode one set's samples to floats: list per sample of per-channel
    value tuples (pos/scale 3, quat 4, rot 1)."""
    names = hdr["names"]
    types = [channel_type(nm) for nm in names]
    comp = hdr["compression"] != 0
    out = []
    for _ in range(hdr["count"]):
        sample = []
        for t in types:
            if t <= CH_SCALE:
                sample.append(tuple(r.f32() for _ in range(3)))
            elif t == CH_QUAT:
                if comp:
                    sample.append(tuple(r.i16() / QUAT_SCALE for _ in range(4)))
                else:
                    sample.append(tuple(r.f32() for _ in range(4)))
            else:
                if comp:
                    sample.append((r.i16() / ROT_SCALE,))
                else:
                    sample.append((r.f32(),))
        out.append(sample)
    return out


def parse_clip_samples_full(seg, exact=True):
    """CharClipSamples rev10 parse (headers, then data for full/one/third).

    Returns the clip dict with "full"/"one"/"third" sample sets, each
    {"names", "offsets", "compression", "count", "samples"} where
    samples[i] is a list of per-channel value tuples.
    """
    r = _R(seg)
    rev = r.u32()
    clip_rev = r.u32()
    header = r.header()
    start = r.f32()
    end = r.f32()
    fps = r.f32()
    flags = r.u32()
    play = r.u32()
    blend = r.f32()
    rng = r.f32()
    rel = r.u8()
    ntrans = r.u32()
    transitions = []
    for _ in range(ntrans):
        dest = r.string()
        nn = r.u32()
        nodes = [(r.f32(), r.f32()) for _ in range(nn)]
        transitions.append({"dest": dest, "nodes": nodes})
    enter = r.string()
    exit_ = r.string()
    nev = r.u32()
    events = []
    for _ in range(nev):
        frame = r.f32()
        script = r.string()
        events.append({"frame": frame, "script": script})
    hdrs = [_parse_bones_header(r) for _ in range(3)]
    sets = []
    for hdr in hdrs:
        samples = _parse_bones_data(r, hdr)
        sets.append({**hdr, "samples": samples})
    if exact and r.remaining() != 0:
        raise ValueError(
            f"CharClipSamples trailing {r.remaining()} bytes after sets")
    return {"rev": rev, "clip_rev": clip_rev, "header": header,
            "start": start, "end": end, "fps": fps, "flags": flags,
            "play_flags": play, "blend_width": blend, "range": rng,
            "relative": rel, "transitions": transitions,
            "enter": enter, "exit": exit_, "events": events,
            "full": sets[0], "one": sets[1], "third": sets[2],
            "_consumed": r.o}


def parse_clip_group(seg, exact=True):
    r = _R(seg)
    rev = r.u32()
    r.header()
    n = r.u32()
    clips = [r.string() for _ in range(n)]
    tail = r.u32() if r.remaining() >= 4 else None
    if exact and r.remaining() != 0:
        raise ValueError(f"CharClipGroup trailing {r.remaining()} bytes")
    return {"rev": rev, "clips": clips, "tail": tail,
            "remaining": r.remaining(), "_consumed": r.o}


def parse_clip_filter(seg, exact=True):
    r = _R(seg)
    rev = r.u32()
    hdr = r.header()
    if exact and r.remaining() != 0:
        raise ValueError(f"CharClipFilter trailing {r.remaining()} bytes")
    return {"rev": rev, "header": hdr, "remaining": r.remaining(),
            "_consumed": r.o}


def parse_mesh_remainder(rem):
    """Mesh strip/group remainder -> groups, bone palette, offset
    matrices and PS2 per-group strip blocks.  Raises ValueError if
    the parse does not consume the remainder exactly."""
    r = _R(rem)
    ng = r.u32()
    if ng > 10000:
        raise ValueError(f"group count {ng} implausible")
    faces = [r.u8() for _ in range(ng)]
    bone0 = r.string()
    bones = []
    mats = []
    if bone0:
        bones = [bone0, r.string(), r.string(), r.string()]
        for _ in range(4):
            mats.append(r.floats(12))
    blocks = []
    for _ in range(ng):
        n_ints = r.u32()
        n_shorts = r.u32()
        ints = [r.u32() for _ in range(n_ints)]
        shorts = []
        for _ in range(n_shorts):
            shorts.append(struct.unpack_from("<H", rem, r.o)[0])
            r.o += 2
        blocks.append({"ints": ints, "shorts": shorts})
    if r.remaining() != 0:
        raise ValueError(
            f"mesh remainder trailing {r.remaining()} bytes")
    return {"groups": faces, "bones": bones, "offset_mats": mats,
            "blocks": blocks}
