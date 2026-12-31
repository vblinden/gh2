#!/usr/bin/env python3
"""Parse Harmonix PS2 ``.milo_ps2`` scene graphs and render UI scenes.

Builds on the container/Tex decoder in ``tools/milo_ps2_decomp.py`` (outer
BinStream, root Dir TOC, embedded RndBitmap textures).  This tool decodes the
non-texture object bodies that follow the TOC, in TOC order:

    Dir (root, rev 24) + per-TOC-object segments, each terminated by
    0xDEADDEAD.  Segment revisions seen in UI/HUD files:
        27 Mat, 28 Mesh, 12 Group/Cam/BandLabel (all RndTransformable based),
        10 Tex/BandButton, 17 Text, 6 TransAnim, 1 AnimFilter, 7 MatAnim ...

Layouts are documented in ``docs/milo_scene_graph.md`` with proven/inferred
status per field.  The headline structures (all verified against the target
UI files and, for the core ones, against all 522 disc files):

* Common Object base (9 bytes after the segment revision):
  ``u32 0, string (usually empty), u8 bool`` -- total 13 bytes including rev.
* Transform block (109 bytes): ``u32 rev=9``, 24 floats = two 4x3 affine
  matrices (4 columns of Vec3: X axis, Y axis, Z axis, translation; first is
  the local transform, second the cached world transform), 2 zero floats,
  ``u8 0``.
* Mesh: transform, parent-group string, a ~25-byte block, material string,
  rep-name string, geometry header ``u32 flags_a, u32 1, u8 0, u32
  vertex_count``, vertices (12 floats each: pos3, normal3, color4, uv2),
  ``u32 face_count``, u16 indices (3 per face), then a strip/aux remainder.
* Group: ``u32 4, u32/f32, u32`` header, transform, parent string, ~25-byte
  block, child count + child-name strings, env string + 8 zero bytes.
* Cam: transform, parent string, 40-byte tail
  ``near, far, fov, 0, 0, 1, 1, 0, 0.02, 0`` (UI cams: 400/1000/0.602).
* Mat (fixed 149+texlen layout for UI mats): 80-byte header at +13 (first
  float is a revision-like u32 at +13, then 19 u32/float slots; the first
  four floats are recorded as ``color_a`` -- semantics inferred), texture
  (TOC) name string at +97, 48-byte tail (common values: float 1.0 at +6,
  float 10.0 at +24, u8 1 at +46).
* BandLabel (rev 12): 3-u32 header, font string, u8, transform, parent,
  ~25-byte block, 9 bytes, text string, 65-byte tail
  ``u32 2, f32 w, f32 h, f32 scale, u32 align, u32, u32, f32, f32, u8, u32,
  f32 x, f32 y, color RGBA``.
* Text (rev 17): object base, ``u32 3, u32 1`` + padding to transform at
  +38, parent string, font string, align u32, text string, 41-byte tail
  (color RGBA + 6 floats + u8; float[8] looks like a size).
* BandButton (rev 10): 4-u32 header, font string, u8, transform at +31,
  parent, ~25-byte block + 4 bytes, linked-button string, u8, text string,
  49-byte tail (``u32 1, f32 w, f32 h=15, f32 1, u32 align, u32, u32,
  f32 0.5, f32 1, u8 1, f32, f32, f32`` -- positions proven, names inferred).

World coordinates are Harmonix PS2: X right, Y forward (away from the UI
camera), Z up.  The standard UI camera (``meta.cam``/``ui.cam`` in the disc)
sits at (0,-768,0) looking along +Y with near 400 / far 1000 / fov 0.602 rad,
which frames roughly a 640x480 area at the Y=0 plane -- hence the default
render bounds X[-320,320] Z[-240,240].

Usage:
    milo_scene.py FILE                        summary of parsed objects
    milo_scene.py FILE --json out.json        full JSON dump
    milo_scene.py FILE --render out.png       orthographic render (X/Z plane)
    milo_scene.py FILE --render out.png --bounds auto
    milo_scene.py FILE --render out.png --size 960x540

Rendering is a static approximation: mesh world matrices are used as saved
(animations via TransAnim/MatAnim are parsed; evaluate/render them with
tools/milo_anim.py -- see docs/milo_animation_format.md)
and text is drawn with a system font (labels are tokens in some files, e.g.
BandLabel text ``splash_anybutton`` is a localisation key, not literal
on-screen text).  See docs/milo_scene_findings.md.
"""
import argparse
import json
import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from milo_ps2_decomp import decompress_outer, parse_root_dir, scan_textures, decode_texture, _try_parse_texture  # noqa: E402

DEADDEAD = b"\xad\xde\xad\xde"


def _r(x, nd=6):
    if isinstance(x, float):
        if math.isnan(x) or math.isinf(x):
            return str(x)
        return round(x, nd)
    return x


def _vec3(v):
    return [_r(float(x)) for x in v]


def _cols_to_matrix(cols):
    """cols = [X,Y,Z,T] each Vec3 -> dict with basis/translation + flat list."""
    return {
        "x_axis": _vec3(cols[0]), "y_axis": _vec3(cols[1]),
        "z_axis": _vec3(cols[2]), "translation": _vec3(cols[3]),
        "columns": [_vec3(c) for c in cols],
    }


def _apply(cols, v):
    return tuple(sum(cols[c][r] * v[c] for c in range(3)) + cols[3][r] for r in range(3))


class Reader:
    def __init__(self, data, warnings, ctx=""):
        self.d = data
        self.pos = 0
        self.warnings = warnings
        self.ctx = ctx

    def warn(self, msg):
        self.warnings.append(f"{self.ctx}: {msg}")

    def need(self, n):
        if self.pos + n > len(self.d):
            raise ValueError(f"overrun at {self.pos}+{n} > {len(self.d)}")

    def u32(self):
        self.need(4)
        v, = struct.unpack_from("<I", self.d, self.pos)
        self.pos += 4
        return v

    def u8(self):
        self.need(1)
        v = self.d[self.pos]
        self.pos += 1
        return v

    def f32(self):
        self.need(4)
        v, = struct.unpack_from("<f", self.d, self.pos)
        self.pos += 4
        return v

    def string(self):
        n = self.u32()
        self.need(n)
        s = self.d[self.pos:self.pos + n].decode("latin1")
        self.pos += n
        return s

    def bytes(self, n):
        self.need(n)
        b = self.d[self.pos:self.pos + n]
        self.pos += n
        return b

    def peek_u32(self, off=0):
        return struct.unpack_from("<I", self.d, self.pos + off)[0]

    def remaining(self):
        return len(self.d) - self.pos


def parse_object_base(rd):
    """u32, string, u8 bool (+ optional subobject, unsupported)."""
    a = rd.u32()
    s = rd.string()
    b = rd.u8()
    if a != 0 or s != "":
        rd.warn(f"object base non-default: u32={a} string={s!r}")
    if b != 0:
        rd.warn("object base bool=1: optional subobject follows (not parsed)")
    return {"u32": a, "string": s, "bool": b}


def parse_transform(rd):
    """109-byte transform block: rev9, 24 floats, 2 floats, u8."""
    start = rd.pos
    rev = rd.u32()
    if rev != 9:
        rd.warn(f"transform rev={rev} (expected 9) at {start}")
    vals = [rd.f32() for _ in range(24)]
    local_cols = [vals[i * 3:(i + 1) * 3] for i in range(4)]
    world_cols = [vals[12 + i * 3:12 + (i + 1) * 3] for i in range(4)]
    tail2 = [rd.f32(), rd.f32()]
    flag = rd.u8()
    if tail2 != [0.0, 0.0] or flag != 0:
        rd.warn(f"transform tail non-default: floats={tail2} u8={flag}")
    return {
        "offset": start, "rev": rev,
        "local": _cols_to_matrix(local_cols),
        "world": _cols_to_matrix(world_cols),
        "_local_cols": local_cols, "_world_cols": world_cols,
    }


def public_transform(t):
    if t is None:
        return None
    return {"offset": t["offset"], "rev": t["rev"], "local": t["local"], "world": t["world"]}


def find_string_at(seg, off, suffix=None):
    """Return (len_off, text, end) for a length-prefixed string at off, or None."""
    if off + 4 > len(seg):
        return None
    n, = struct.unpack_from("<I", seg, off)
    if n > 4096 or off + 4 + n > len(seg):
        return None
    raw = seg[off + 4:off + 4 + n]
    if not all(32 <= c < 127 for c in raw):
        return None
    txt = raw.decode("latin1")
    if suffix is not None and not txt.endswith(suffix):
        return None
    return off, txt, off + 4 + n


def find_mat_string(seg, start, max_scan=48):
    for off in range(start, min(start + max_scan, len(seg) - 4)):
        got = find_string_at(seg, off, ".mat")
        if got:
            return got
    return None


def scan_strings(seg, start=0):
    """All plausible length-prefixed strings (for fallbacks/diagnostics)."""
    out = []
    for off in range(start, len(seg) - 4):
        got = find_string_at(seg, off)
        if got and len(got[1]) >= 2:
            # avoid reporting suffixes of a real string: require previous
            # parse alignment is unknown, so just collect; caller filters.
            out.append(got)
    return out


# ---------------------------------------------------------------- segments

def manual_tex_rec(stream, body_off):
    """Like milo_ps2_decomp._try_parse_texture but allowing an empty filename
    (e.g. winner_photo0.tex in endgame.milo_ps2: 128x128 4bpp, no name)."""
    i = body_off - 4
    if i < 0 or stream[i:i + 4] != DEADDEAD or i + 33 > len(stream):
        return None
    width, height, bits, name_len = struct.unpack_from("<IIII", stream, body_off + 13)
    if not (0 < width <= 4096 and 0 < height <= 4096 and bits in (4, 8, 16, 24, 32)):
        return None
    if name_len > 255 or body_off + 29 + name_len > len(stream):
        return None
    filename = stream[body_off + 29:body_off + 29 + name_len]
    fend = body_off + 29 + name_len
    if fend + 9 > len(stream):
        return None
    field44, field48 = struct.unpack_from("<II", stream, fend)
    flag = stream[fend + 8]
    if field48 != 1 or flag not in (0, 1):
        return None
    if stream[fend + 9:fend + 13] == DEADDEAD:
        return {"offset": i, "width": width, "height": height, "bits": bits,
                "filename": filename.decode("latin1"), "field44": field44,
                "flag": flag, "embedded": False, "mip_count": 0, "flags": None,
                "data_offset": None, "end": fend + 9, "palette_count": 0}
    if fend + 41 > len(stream):
        return None
    ps = stream[fend + 9:fend + 41]
    if ps[0] != 1 or ps[1] != bits:
        return None
    flags, = struct.unpack_from("<I", ps, 2)
    mip_count = ps[6]
    w16, h16, row_bytes = struct.unpack_from("<HHH", ps, 7)
    if (w16, h16) != (width, height) or ps[13:32] != b"\x00" * 19 or mip_count > 6:
        return None
    palette_count = (1 << bits) if bits < 9 and (flags & 0x38) == 0 else 0
    data_offset = fend + 41
    total = (width * height * bits) // 8
    for level in range(1, mip_count + 1):
        total += ((width >> level) * (height >> level) * bits) // 8
    end = data_offset + palette_count * 4 + total
    if end > len(stream):
        return None
    if end != len(stream) and stream[end:end + 4] != DEADDEAD:
        return None
    return {"offset": i, "width": width, "height": height, "bits": bits,
            "filename": filename.decode("latin1"), "field44": field44,
            "flag": flag, "embedded": True, "mip_count": mip_count,
            "flags": flags, "data_offset": data_offset, "end": end,
            "palette_count": palette_count}


def split_segments(stream, root):
    """Sequential segment walk in TOC order (Tex lengths are computed, so a
    0xDEADDEAD byte pattern inside Tex pixels cannot desync the walk)."""
    segs = []  # (stream_offset_of_body, body_bytes)
    # root segment: body until first DEADDEAD at/after toc_end
    end0 = stream.find(DEADDEAD, root["toc_end"])
    if end0 < 0:
        raise ValueError("root segment terminator not found")
    segs.append((0, stream[:end0]))
    pos = end0 + 4
    for typ, _name in root["toc"]:
        start = pos
        if typ == "Tex":
            rec = _try_parse_texture(stream, start - 4) or manual_tex_rec(stream, start)
            if rec is not None:
                body_end = rec["end"] if rec["embedded"] else rec["end"]
                # rec["end"] is offset of next DEADDEAD (or EOF)
                segs.append((start, stream[start:body_end]))
                pos = body_end + 4 if stream[body_end:body_end + 4] == DEADDEAD else body_end
                continue
        nxt = stream.find(DEADDEAD, start)
        if nxt < 0:
            segs.append((start, stream[start:]))
            pos = len(stream)
        else:
            segs.append((start, stream[start:nxt]))
            pos = nxt + 4
    return segs


# ------------------------------------------------------------------ parsers

def parse_mat(seg, warnings, ctx):
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    subrev = rd.u32()
    hdr_u32 = [struct.unpack_from("<I", seg, 17 + 4 * i)[0] for i in range(19)]
    hdr_f32 = [_r(float(struct.unpack_from("<f", seg, 17 + 4 * i)[0])) for i in range(19)]
    rd.pos = 97
    tex = rd.string()
    tail = seg[rd.pos:]
    tail_info = {"len": len(tail), "hex": tail.hex() if len(tail) <= 64 else tail[:16].hex() + "..."}
    if len(tail) >= 28:
        tail_info["float_at_6"] = _r(float(struct.unpack_from("<f", tail, 6)[0]))
        tail_info["float_at_24"] = _r(float(struct.unpack_from("<f", tail, 24)[0]))
    if len(tail) != 48:
        rd.warn(f"mat tail len {len(tail)} (expected 48); extra strings in tail: "
                f"{[t for _, t, _ in scan_strings(tail) if len(t) >= 3][:4]}")
    return {
        "rev": rev, "object_base": base, "subrev_at_13": subrev,
        "header_u32_from_17": hdr_u32, "header_f32_from_17": hdr_f32,
        "color_a_f32_17_32": hdr_f32[0:4],
        # header floats[8] / [12] behave as UV repeat scales (brick 4x3,
        # ss_bigwall 3x12, most UI mats 1x1) -- inferred, see docs.
        "uv_scale_inferred": [hdr_f32[8], hdr_f32[12]],
        "texture": tex, "tail": tail_info,
    }, rd


def parse_mesh(seg, warnings, ctx):
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    if rd.d[13:17] != b"\x09\x00\x00\x00":
        rd.warn(f"mesh transform rev check failed at 13: {seg[13:17].hex()}")
    rd.pos = 13
    tf = parse_transform(rd)
    parent = rd.string()  # at 122 in the common layout
    block_start = rd.pos
    got = find_mat_string(seg, block_start)
    if got is None:
        # meshes with an empty material string (e.g. amp_tube_glow.mesh):
        # mat string (possibly empty) sits ~25 bytes after the parent.
        for skip in (25, 24, 26, 23):
            cand = find_string_at(seg, block_start + skip)
            if cand is not None:
                # validate: rep string + geometry header must follow
                try:
                    _rd = Reader(seg, warnings, ctx)
                    _rd.pos = cand[2]
                    _rep = _rd.string()
                    _a, _b = _rd.u32(), _rd.u32(); _c = _rd.u8(); _vc = _rd.u32()
                    if _b == 1 and _a in (0, 31, 63) and _c == 0 \
                            and _rd.pos + _vc * 48 <= len(seg):
                        got = cand
                        break
                except Exception:
                    continue
    if got is None:
        raise ValueError("mesh: material string not found after parent")
    mat_off, mat_name, mat_end = got
    block_raw = seg[block_start:mat_off]
    rd.pos = mat_end
    rep = rd.string()
    geom_start = rd.pos
    flags_a = rd.u32()
    flags_b = rd.u32()
    flag_c = rd.u8()
    vcount = rd.u32()
    verts = []
    for _ in range(vcount):
        vals = [rd.f32() for _ in range(12)]
        verts.append(vals)
    fcount = rd.u32() if rd.remaining() >= 4 else 0
    indices = []
    for _ in range(fcount * 3):
        if rd.remaining() < 2:
            rd.warn("mesh indices truncated")
            break
        indices.append(struct.unpack_from("<H", seg, rd.pos)[0])
        rd.pos += 2
    remainder = seg[rd.pos:]
    # bounds (local + world)
    def bounds(pts):
        if not pts:
            return None
        return {
            "min": [_r(float(min(p[i] for p in pts))) for i in range(3)],
            "max": [_r(float(max(p[i] for p in pts))) for i in range(3)],
        }
    local_pts = [tuple(v[0:3]) for v in verts]
    world_cols = tf["_world_cols"]
    local_cols = tf["_local_cols"]
    world_pts = [_apply(world_cols, p) for p in local_pts]
    if all(w == (0, 0, 0) for w in world_pts) and local_pts:
        rd.warn("mesh world matrix is zero; falling back to local matrix for bounds")
        world_pts = [_apply(local_cols, p) for p in local_pts]
    uvs = [(v[10], v[11]) for v in verts]
    uv_bounds = None
    if uvs:
        uv_bounds = {
            "min": [_r(float(min(u[i] for u in uvs))) for i in range(2)],
            "max": [_r(float(max(u[i] for u in uvs))) for i in range(2)],
        }
    out = {
        "rev": rev, "object_base": base, "transform": public_transform(tf),
        "parent": parent, "block_after_parent_hex": block_raw.hex(),
        "block_after_parent_len": len(block_raw),
        "material": mat_name, "rep_name": rep,
        "geom_flags_a": flags_a, "geom_flags_b": flags_b, "geom_flag_c": flag_c,
        "vertex_count": vcount, "face_count": fcount,
        "indices": indices if vcount <= 512 else indices[:1536],
        "_indices_full": indices,
        "indices_truncated_in_json": vcount > 512,
        "local_bounds": bounds(local_pts), "world_bounds": bounds(world_pts),
        "uv_bounds": uv_bounds,
        "remainder_len": len(remainder),
        "remainder_hex_prefix": remainder[:32].hex(),
        "_verts": verts, "_world_pts": world_pts,
    }
    if len(block_raw) not in (24, 25):
        rd.warn(f"mesh block after parent is {len(block_raw)} bytes (expected 24/25)")
    if remainder:
        # common strip-section sizes were observed but not fully decoded
        pass
    return out, rd


def parse_group(seg, warnings, ctx, toc_names):
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    a = rd.u32(); b_u32 = rd.peek_u32(); b = rd.u32(); c = rd.u32()
    tf = parse_transform(rd)
    parent = rd.string()
    # find child list: try small skips for the ~25-byte block
    best = None
    for skip in range(0, 64):
        off = rd.pos + skip
        if off + 4 > len(seg):
            break
        cc, = struct.unpack_from("<I", seg, off)
        if cc > 400:
            continue
        p = off + 4; kids = []; ok = True
        for _ in range(cc):
            got = find_string_at(seg, p)
            if got is None:
                ok = False; break
            kids.append(got[1]); p = got[2]
        if not ok:
            continue
        tail = seg[p:]
        # tail should be: env string + 8 bytes, or 12 bytes total
        tail_ok = False
        if len(tail) == 12:
            tail_ok = True
        else:
            g2 = find_string_at(seg, p)
            if g2 and len(seg) - g2[2] == 8:
                tail_ok = True
        if tail_ok:
            best = (skip, kids, p)
            break
    if best is None:
        rd.warn("group child list not located by block-skip search; "
                "falling back to TOC-name strings in segment")
        kids = [t for _, t, _ in scan_strings(seg)
                if t in toc_names]
        # de-duplicate preserving order (parent string may repeat a name)
        seen = set(); ded = []
        for k in kids:
            if k not in seen:
                seen.add(k); ded.append(k)
        tf_j = public_transform(tf)
        return {"rev": rev, "object_base": base, "hdr4": a, "hdr_b_u32": b_u32,
                "hdr_b_f32": _r(float(struct.unpack_from("<f", struct.pack("<I", b_u32))[0])),
                "hdr_c": c, "transform": tf_j, "parent": parent,
                "block_len": None, "children": ded, "children_fallback": True,
                "env_tail_hex": seg[-16:].hex()}, rd
    skip, kids, kids_end = best
    block_raw = seg[rd.pos:rd.pos + skip]
    tail = seg[kids_end:]
    env = ""
    g2 = find_string_at(seg, kids_end)
    if g2 and len(seg) - g2[2] == 8:
        env = g2[1]
    return {"rev": rev, "object_base": base, "hdr4": a, "hdr_b_u32": b_u32,
            "hdr_b_f32": _r(float(struct.unpack_from("<f", struct.pack("<I", b_u32))[0])),
            "hdr_c": c, "transform": public_transform(tf), "parent": parent,
            "block_len": skip, "block_hex": block_raw.hex(),
            "children": kids, "env": env, "tail_len": len(tail)}, rd


def parse_cam(seg, warnings, ctx):
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    rd.pos = 13
    tf = parse_transform(rd)
    parent = rd.string()
    tail_vals = []
    while rd.remaining() >= 4:
        tail_vals.append(_r(float(rd.f32())))
    names = ["near_inferred", "far_inferred", "fov_rad_inferred", "zero4", "zero5",
             "one6", "one7", "zero8", "near_factor_inferred", "zero10"]
    tail = {names[i]: tail_vals[i] for i in range(min(len(names), len(tail_vals)))}
    if len(tail_vals) != 10:
        rd.warn(f"cam tail has {len(tail_vals)} floats (expected 10)")
    return {"rev": rev, "object_base": base, "transform": public_transform(tf),
            "parent": parent, "tail_floats": tail_vals, "tail_named_inferred": tail,
            "_world_cols": tf["_world_cols"]}, rd


def _camshot_mats(seg):
    """World transform matrices embedded in a CamShot segment.

    A CamShot (world/<venue>/gen/<venue>.milo_ps2, rev 20) carries
    one to four 12-float affine poses (columns X,Y,Z,T as in the
    transform block layout) at unaligned offsets: validated against
    every shot in all eight venue files, the poses are start/end
    keyframes of the authored camera move (balcony shots are
    near-identical pairs, intro shots dolly between them,
    band_POV poses sit behind the band looking back at the crowd).
    The surrounding body is a property stream (symbol tags such as
    `distance`/`near`, `facing`/`right`, `solo`, `hide_crowd`,
    focus-mesh strings) whose exact node format is not decoded;
    only poses + strings are extracted [inferred: pose semantics
    from position/axis plausibility per venue, see
    docs/milo_animation_format.md CamShot addendum].
    """
    out = []
    for base in range(0, len(seg) - 48):
        vals = struct.unpack_from("<12f", seg, base)
        if not all(math.isfinite(v) for v in vals):
            continue
        cols = [vals[i * 3:(i + 1) * 3] for i in range(3)]
        norms = [math.sqrt(sum(v * v for v in c)) for c in cols]
        if not all(abs(n - 1.0) < 0.03 for n in norms):
            continue
        def dot(a, b):
            return sum(x * y for x, y in zip(a, b))
        if (abs(dot(cols[0], cols[1])) > 0.05
                or abs(dot(cols[0], cols[2])) > 0.05
                or abs(dot(cols[1], cols[2])) > 0.05):
            continue
        if out and base < out[-1][0] + 48:
            continue  # overlapping hit of the same matrix
        trans = vals[9:12]
        if not all(abs(t) < 20000.0 for t in trans):
            continue
        out.append((base, _cols_to_matrix(
            [list(cols[0]), list(cols[1]), list(cols[2]), list(trans)])))
    return [{"offset": off, **m} for off, m in out]


def _camshot_read_node(rd):
    """One BinStream DataNode (the encoding also used inside .dtb
    files, see tools/dtb.py): u32 tag, then payload.  Tags proven by
    the CamShot property streams (see parse_camshot): 0 = i32 int,
    1 = f32 float, 5 = symbol string, 4 = object-name string
    (waypoints / next_shot), 0x10 = array (u16 count + u32 pad +
    child nodes).  Other string tags (2,6,7,8,9,0x12,0x20-0x24 in
    the DTB table) are read as length-prefixed strings."""
    tag = rd.u32()
    if tag == 0:
        return {"tag": 0, "type": "int", "value": _rd_i32(rd)}
    if tag == 1:
        return {"tag": 1, "type": "float", "value": _r(rd.f32())}
    if tag in (2, 4, 5, 6, 7, 8, 9, 0x12, 0x20, 0x21, 0x22, 0x23, 0x24):
        return {"tag": tag, "type": "symbol" if tag == 5 else "string",
                "value": rd.string()}
    if tag in (0x10, 0x11, 0x13):
        # array header: u16 count + u32 pad (dtb.py skips 6 bytes)
        cnt = struct.unpack_from("<H", rd.d, rd.pos)[0]
        rd.pos += 2
        pad = rd.u32()
        kids = []
        for _ in range(cnt):
            kids.append(_camshot_read_node(rd))
        return {"tag": tag, "type": "array", "pad_u32": pad, "value": kids}
    raise ValueError(f"camshot property node: unknown tag {tag:#x} at {rd.pos - 4}")


def _rd_i32(rd):
    v, = struct.unpack_from("<i", rd.d, rd.pos)
    rd.pos += 4
    return v


def _camshot_region_strings(seg, lo, hi):
    """Non-empty length-prefixed strings fully inside seg[lo:hi]."""
    out = []
    seen_off = set()
    for off in range(lo, max(lo, hi - 4)):
        got = find_string_at(seg, off)
        if got is None:
            continue
        _lenoff, txt, end = got
        if end > hi or len(txt) < 3:
            continue
        if any(off < e and s > off for s, e in seen_off):
            continue
        seen_off.add((off, end))
        out.append({"offset": off, "text": txt})
    # drop strings nested inside an earlier string
    ded = []
    last_end = -1
    for s in out:
        if s["offset"] >= last_end:
            ded.append(s["text"])
            last_end = s["offset"] + 4 + len(s["text"])
    return ded


def parse_camshot(seg, warnings, ctx):
    """CamShot rev20 (venue director shot library).

    Layout decoded and validated on all 441 CamShots in the eight
    venue gen files (base + _coop/_mp variants); see
    docs/milo_animation_format.md section 11 for the evidence:

    * Object base: u32 0, family string ("band"), u8 bool 1.
    * Property stream: u32 node count N, u16 pad (0), then N
      BinStream DataNodes (_camshot_read_node) forming key/value
      pairs -- the director gating properties (`distance` symbol,
      `facing` symbol, `special` bool, `solo` symbol, `hide_crowd`
      bool, `force_char_lod` int, `walk_ok`/`starpower_ok`/
      `far_starpower_ok`/`jump_ok`/`low_excitement_ok`/
      `crowd_face_camera` bools, `bad_waypoints` array of waypoint
      object strings, `next_shot` object string), named after the
      CamShot editor fields in world/gen/world_objects.dtb.
    * Frame-list header (16 bytes): u32 4 (constant in all 441),
      f32 b (0 in 242 shots, up to ~10379; semantics unknown,
      possibly a saved duration/counter), u32 c in {0,1}
      (unknown bool), u32 frame_count.
    * frame_count camera frames.  Frame 0 is inline (4 pre-floats
      before its pose); frames >= 1 usually carry a 13-byte rev20
      empty-object header plus 8 pre-floats before the pose, but
      some shots (solo variants) omit the header, so frames are
      extracted pose-anchored (poses from _camshot_mats, whose
      count equals frame_count in all 441 shots):
        pre-floats (immediately before the 12-float pose; the last
          is the frame FOV in radians, observed 0.21..1.22 or 0 for
          "engine default" [inferred from value ranges];
          frames >= 1 carry up to 4 more small floats before it --
          tilt/roll candidates, not individually identified),
        pose (12 floats, columns X/Y/Z/T; eye = T, forward = Y,
          up = Z [Cam-node convention]),
        5 post-floats [target_a, target_b, ~0.5, interp_duration,
          ~0.9] (interp_duration in seconds [inferred]: values
          0.03..6 group at 0.4/0.6/1.0/1.2/2.0),
        focus strings (character + focus mesh/bone names between
          the post-floats and the next pose, e.g. guitarist0 /
          bone_spine1.mesh; pairs may be empty).
    * Tail after the last frame: a rev20 sentinel block with nine
      floats (slots 5..8 are usually 10 / 10000 / 0.9 / -1), the
      category string (INTRO / flr_near_rt / ... [inferred: first
      non-focus string after the last pose]) and remaining tail
      words/actor strings (crowd, singer, ...), preserved raw.
    """
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    poses = _camshot_mats(seg)
    out = {"rev": rev, "object_base": base, "poses": poses,
           "prop_nodes": [], "props": {}, "frames": [],
           "category_inferred": None,
           "note": "CamShot props + frame header + pose-anchored "
                   "frames decoded (docs/milo_animation_format.md "
                   "s11); per-frame separators/tail sentinel are "
                   "partially identified"}
    try:
        prop_count = rd.u32()
        prop_pad = struct.unpack_from("<H", seg, rd.pos)[0]
        rd.pos += 2
        out["prop_stream_pad_u16"] = prop_pad
        nodes = []
        for _ in range(prop_count):
            nodes.append(_camshot_read_node(rd))
        out["prop_nodes"] = nodes
        props = {}
        for i in range(0, len(nodes) - 1, 2):
            k = nodes[i].get("value")
            v = nodes[i + 1]
            if isinstance(k, str):
                if v.get("type") == "array":
                    props[k] = [c.get("value") for c in v.get("value") or []]
                else:
                    props[k] = v.get("value")
        out["props"] = props
        a = rd.u32()
        b = rd.f32()
        c = rd.u32()
        frame_count = rd.u32()
        out["frames_header"] = {"u32_at_0": a, "f32_at_4": _r(b),
                                "u32_at_8": c, "frame_count": frame_count}
        if frame_count != len(poses):
            rd.warn(f"camshot frame_count {frame_count} != poses "
                    f"found {len(poses)}")
        for fi, pm in enumerate(poses):
            poff = pm["offset"]
            npre = 4 if fi == 0 else 8
            pre = []
            for k in range(npre):
                at = poff - 4 * (k + 1)
                if at < 0:
                    pre.append(0.0)
                else:
                    pre.append(_r(float(struct.unpack_from("<f", seg, at)[0])))
            pre = pre[::-1]
            post = []
            for k in range(5):
                at = poff + 48 + 4 * k
                if at + 4 <= len(seg):
                    post.append(_r(float(struct.unpack_from("<f", seg, at)[0])))
            region_lo = poff + 48 + 20 + 4
            if fi + 1 < len(poses):
                region_hi = poses[fi + 1]["offset"] - 32
            else:
                # last frame: focus block(s) end at the tail
                # sentinel (rev20 + empty-object header); fall
                # back to a +80 cap for headerless (solo) variants
                pat = seg.find(b"\x14\x00\x00\x00" + b"\x00" * 9,
                               poff + 48 + 24)
                if pat >= 0:
                    region_hi = pat
                else:
                    region_hi = min(len(seg), poff + 48 + 24 + 80)
            focus = _camshot_region_strings(seg, region_lo, max(region_lo, region_hi))
            out["frames"].append({
                "index": fi, "pose_offset": poff, "pose": pm,
                "pre_floats": pre,
                "fov_inferred": pre[-1] if pre else None,
                "post_floats": post,
                "interp_duration_inferred": post[3] if len(post) > 3 else None,
                "focus_strings": focus,
            })
        if poses:
            last = poses[-1]
            tail_strings = _camshot_region_strings(
                seg, last["offset"] + 48 + 24, len(seg))
            focus_last = set(out["frames"][-1]["focus_strings"]) if out["frames"] else set()
            for s in tail_strings:
                if s not in focus_last:
                    out["category_inferred"] = s
                    break
            out["tail_strings"] = tail_strings
            out["tail_len_after_last_pose"] = len(seg) - (last["offset"] + 48)
    except Exception as e:
        rd.warn(f"camshot property/frame decode failed: {e}")
    strs = []
    seen = set()
    for _, t, _ in scan_strings(seg):
        if t not in seen and len(t) >= 3:
            seen.add(t)
            strs.append(t)
    out["strings"] = strs[:32]
    return out, rd


def _label_tail65(tail, rd):
    if len(tail) != 65:
        rd.warn(f"label tail len {len(tail)} (expected 65)")
        return {"len": len(tail), "hex": tail.hex()}
    u = lambda off: struct.unpack_from("<I", tail, off)[0]
    f = lambda off: _r(float(struct.unpack_from("<f", tail, off)[0]))
    return {
        "u32_at_0": u(0), "f32_at_4_w": f(4), "f32_at_8_h": f(8),
        "f32_at_12_scale": f(12), "u32_at_16_align": u(16),
        "u32_at_20": u(20), "u32_at_24": u(24), "f32_at_28": f(28),
        "f32_at_32": f(32), "u8_at_36": tail[36], "u32_at_37": u(37),
        "f32_at_41_x": f(41), "f32_at_45_y": f(45),
        "color_rgba_at_49": [f(49), f(53), f(57), f(61)],
    }


def parse_bandlabel(seg, warnings, ctx):
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    hdr = [rd.u32(), rd.u32(), rd.u32()]
    font = rd.string()
    u8 = rd.u8()
    tf = parse_transform(rd)
    parent = rd.string()
    block_start = rd.pos
    # text string: last string whose tail is 65 bytes
    text = None; text_end = None; text_off = None
    for off in range(block_start, len(seg) - 4):
        got = find_string_at(seg, off)
        if got and len(seg) - got[2] == 65:
            text_off, text, text_end = got
            break
    if text is None:
        raise ValueError("bandlabel text string (tail=65) not found")
    between = seg[block_start:text_off]
    tail = _label_tail65(seg[text_end:], rd)
    return {"rev": rev, "header_3u32": hdr, "font": font, "u8_after_font": u8,
            "transform": public_transform(tf), "parent": parent,
            "between_parent_and_text_hex": between.hex(),
            "text": text, "tail": tail, "_tf": tf}, rd


def parse_bandbutton(seg, warnings, ctx):
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    # BandButton header is four u32s (0,1,1,0 in main.milo samples), unlike
    # BandLabel's three -- font string starts at +20, transform rev9 at +31.
    hdr = [rd.u32(), rd.u32(), rd.u32(), rd.u32()]
    font = rd.string()
    u8 = rd.u8()
    tf = parse_transform(rd)
    parent = rd.string()
    block_start = rd.pos
    text = None; text_end = None; text_off = None
    for off in range(block_start, len(seg) - 4):
        got = find_string_at(seg, off)
        if got and len(seg) - got[2] == 49:
            text_off, text, text_end = got
            break
    if text is None:
        raise ValueError("bandbutton text string (tail=49) not found")
    between = seg[block_start:text_off]
    # linked button string is usually the string just before text
    linked = None
    for off in range(text_off - 4, block_start - 1, -1):
        got = find_string_at(seg, off)
        if got and got[2] <= text_off and got[2] >= text_off - 8:
            linked = got[1]; break
    tail = seg[text_end:]
    tail_j = {"len": len(tail), "hex": tail.hex()}
    if len(tail) == 49:
        f = lambda o: _r(float(struct.unpack_from("<f", tail, o)[0]))
        u = lambda o: struct.unpack_from("<I", tail, o)[0]
        tail_j.update({
            "u32_at_0": u(0), "f32_at_4_w": f(4), "f32_at_8_h": f(8),
            "f32_at_12": f(12), "u32_at_16_align": u(16), "u32_at_20": u(20),
            "u32_at_24": u(24), "f32_at_28": f(28), "f32_at_32": f(32),
            "u8_at_36": tail[36], "f32_at_37": f(37), "f32_at_41": f(41),
            "f32_at_45": f(45),
        })
    return {"rev": rev, "header_4u32": hdr, "font": font, "u8_after_font": u8,
            "transform": public_transform(tf), "parent": parent,
            "between_parent_and_text_hex": between.hex(),
            "linked_button_inferred": linked, "text": text, "tail": tail_j,
            "_tf": tf}, rd


def parse_text(seg, warnings, ctx):
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    subrev = rd.u32(); field17 = rd.u32()
    # padding to transform at +38 (bytes 21..37 are zero in samples)
    rd.pos = 38
    tf = parse_transform(rd)  # ends at 147
    parent = rd.string()
    font = rd.string()
    align = rd.u32()
    text = rd.string()
    tail = seg[rd.pos:]
    tail_j = {"len": len(tail)}
    if len(tail) == 41:
        floats = [_r(float(struct.unpack_from("<f", tail, 4 * i)[0])) for i in range(10)]
        tail_j["floats"] = floats
        tail_j["color_rgba"] = floats[0:4]
        tail_j["float8_size_inferred"] = floats[8]
        tail_j["last_u8"] = tail[40]
    else:
        tail_j["hex"] = tail.hex()
        rd.warn(f"text tail len {len(tail)} (expected 41)")
    return {"rev": rev, "object_base": base, "subrev_at_13": subrev,
            "u32_at_17": field17, "transform": public_transform(tf),
            "parent": parent, "font": font, "align_u32": align,
            "text": text, "tail": tail_j, "_tf": tf}, rd


ANIM_TYPES = ("TransAnim", "MatAnim", "AnimFilter", "EnvAnim", "ParticleSysAnim",
              "MeshAnim", "LightAnim", "CamAnim")


def _parse_anim_header(rd):
    """Shared Anim sub-object header at +13 (TransAnim/MatAnim/AnimFilter/
    Group/ParticleSysAnim/... all derive from Anim): u32 a (4 in samples),
    f32 b, u32 c.  Editor (rnd_objects.dtb) exposes Anim.rate; AnimFilter
    adds period/scale/start/end/offset/type.  b is recorded verbatim as
    ``hdr_b_f32`` -- period vs saved current-frame semantics are discussed
    in docs/milo_animation_format.md [inferred]; c fits ANIM_ENUM
    (0 kAnimRange, 1 kAnimLoop, 2 kAnimShuttle) [inferred]."""
    a = rd.u32()
    b = rd.f32()
    c = rd.u32()
    return a, b, c


def parse_transanim(seg, warnings, ctx):
    """TransAnim rev6 [proven: parses all 277 TransAnims in ui+hud+track
    exactly to segment end].  Layout (offsets from segment start):
    rev6, Object base (13B), u32 4, f32 hdr_b, u32 hdr_c, string target,
    u32 rot_count, rot_count x (quat xyzw + time) f32x5,
    u32 trans_count, trans_count x (pos xyz + time) f32x4,
    string name, u8 flag, u8 pad, u32 scale_count,
    scale_count x (scale xyz + time) f32x4, 3 trailing bytes (zero).
    Keys are absolute local pose values of the target (proven against
    rest locals); times are in the anim's own frame units."""
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    a, b_f32, c = _parse_anim_header(rd)
    target, rot, trans, name_str, flag, scale = None, [], [], None, None, []
    try:
        target = rd.string()
        rc = rd.u32()
        if rc > 100000:
            raise ValueError(f"rot count {rc} implausible")
        for _ in range(rc):
            rot.append([_r(rd.f32()) for _ in range(5)])
        tc = rd.u32()
        if tc > 100000:
            raise ValueError(f"trans count {tc} implausible")
        for _ in range(tc):
            trans.append([_r(rd.f32()) for _ in range(4)])
        name_str = rd.string()
        flag = rd.u8()
        pad = rd.u8()
        sc = rd.u32()
        if sc > 100000:
            raise ValueError(f"scale count {sc} implausible")
        for _ in range(sc):
            scale.append([_r(rd.f32()) for _ in range(4)])
        trail = rd.bytes(rd.remaining())
        if len(trail) != 3:
            rd.warn(f"transanim trailing {len(trail)} bytes (expected 3): {trail.hex()}")
        if pad != 0:
            rd.warn(f"transanim pad byte {pad} (expected 0)")
    except Exception as e:
        rd.warn(f"transanim body parse failed: {e}")
    times = [k[-1] for k in rot + trans + scale]
    return {"rev": rev, "object_base": base, "hdr_at_13": [a, c], "hdr_a": a,
            "hdr_b_f32": _r(b_f32), "hdr_at_17_f32": _r(b_f32), "hdr_c": c,
            "target": target, "rot_keys": rot, "trans_keys": trans,
            "scale_keys": scale, "name_str": name_str,
            "scale_flag_u8": flag, "keycount_at_after_target": len(rot),
            "max_key_time": max(times) if times else None}, rd


def parse_matanim(seg, warnings, ctx):
    """MatAnim rev7 [proven: parses all 173 MatAnims in ui+hud+track
    exactly].  Header as TransAnim, then string target_mat, string name,
    six count-prefixed channels: color RGBA+time (5/B), alpha value+time
    (2), tex-offset vec3+time (4), tex-scale vec3+time (4), tex-rotation
    vec3+time (4) [channel names inferred from values], tex-swap
    (string tex_name + time) repeated.  Channel semantics in
    docs/milo_animation_format.md."""
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    a, b_f32, c = _parse_anim_header(rd)
    target = name_str = None
    chans, tex_keys = [], []
    try:
        target = rd.string()
        name_str = rd.string()
        for stride in (5, 2, 4, 4, 4):
            cnt = rd.u32()
            if cnt > 100000:
                raise ValueError(f"channel count {cnt} implausible")
            keys = [[_r(rd.f32()) for _ in range(stride)] for _ in range(cnt)]
            chans.append(keys)
        tcnt = rd.u32()
        if tcnt > 100000:
            raise ValueError(f"tex count {tcnt} implausible")
        for _ in range(tcnt):
            tex_name = rd.string()
            tex_keys.append([tex_name, _r(rd.f32())])
        if rd.remaining() != 0:
            rd.warn(f"matanim {rd.remaining()} trailing bytes unparsed")
    except Exception as e:
        rd.warn(f"matanim body parse failed: {e}")
    names = ["color_rgba", "alpha", "tex_offset", "tex_scale", "tex_rotation"]
    channels = {names[i]: chans[i] for i in range(len(chans))}
    return {"rev": rev, "object_base": base, "hdr_a": a, "hdr_b_f32": _r(b_f32),
            "hdr_c": c, "target": target, "name_str": name_str,
            "channels": channels, "tex_keys": tex_keys}, rd


def parse_animfilter(seg, warnings, ctx):
    """AnimFilter rev1 [proven layout; field names from rnd_objects.dtb
    editor: anim, start, end, offset, scale, period, type].
    Header as above (hdr_b is the filter period slot [inferred]), string
    target_anim, f32 scale, f32 start, f32 offset, f32 end, u32 tail_a,
    u32 tail_b.  Filtered frame = offset + group_frame*scale, wrapped /
    clamped / shuttled into [start, end] by hdr_c type [inferred]."""
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    a, b_f32, c = _parse_anim_header(rd)
    target = None
    rest = {}
    try:
        target = rd.string()
        rest = {"scale": _r(rd.f32()), "start": _r(rd.f32()),
                "offset": _r(rd.f32()), "end": _r(rd.f32()),
                "tail_u32_a": rd.u32(), "tail_u32_b": rd.u32()}
        if rd.remaining() != 0:
            rd.warn(f"animfilter {rd.remaining()} trailing bytes")
    except Exception as e:
        rd.warn(f"animfilter body parse failed: {e}")
    out = {"rev": rev, "object_base": base, "hdr_a": a, "hdr_b_f32": _r(b_f32),
           "hdr_c": c, "target_anim": target}
    out.update(rest)
    return out, rd


def parse_uilist(seg, warnings, ctx, toc_names=()):
    """UIList rev2 (partial).  Header: rev, u32, u32, string type_name
    (e.g. "song"), u8, then a float/colour stream, a string naming the
    container view (e.g. "ss_songlist.view"), then tail u32s/floats
    (editor fields spacing/arrow_offset/display_num/circular/
    fade_offset/scroll_time per ui_objects.dtb; exact tail order
    [unknown] -- raw values preserved)."""
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    u4 = rd.u32(); u8_ = rd.u32()
    try:
        type_name = rd.string()
    except Exception as e:
        rd.warn(f"uilist type string failed: {e}")
        return {"rev": rev, "len": len(seg)}, rd
    start = rd.pos
    u8_after = rd.u8()
    # locate the container-view string: a length-prefixed TOC name
    view_name, view_off, view_end = None, None, None
    for off in range(rd.pos, len(seg) - 4):
        got = find_string_at(seg, off)
        if got and got[1] in toc_names and (got[1].endswith(".view") or got[1].endswith(".grp")):
            view_off, view_name, view_end = got
            break
    pre_off = start + 1
    pre_floats = []
    if view_off is not None:
        for i in range(pre_off, view_off - 4, 4):
            pre_floats.append(_r(float(struct.unpack_from("<f", seg, i)[0])))
    tail_u32s = []
    if view_end is not None:
        for i in range(view_end, len(seg) - 3, 4):
            tail_u32s.append(struct.unpack_from("<I", seg, i)[0])
    return {"rev": rev, "hdr_u32_at_4": u4, "hdr_u32_at_8": u8_,
            "type_name": type_name, "u8_after_type": u8_after,
            "pre_floats": pre_floats, "target_view": view_name,
            "tail_u32s": tail_u32s, "tail_hex": seg[view_end:].hex() if view_end else "",
            "note": "UIList colour stream + tail fields preserved raw; "
                    "editor field order [unknown], see docs/milo_animation_format.md"}, rd


def parse_particlesys(seg, warnings, ctx):
    """ParticleSys rev27 [proven layout: parses all 216 ParticleSys
    segments on disc exactly to segment end, incl. the point-list
    tail of web_lights_glows.part].

    Header: rev27, Object base, Anim header (superclasses Anim+Draw+
    Trans), Trans transform block (109B). Then the particle body:
      string  parent      owning group/view ("" for tail_bonus.part)
      u32     subrev      3 in all 216 samples
      u8      flag_a      0/1 (210x1, 6x0 on disc)
      41 x f32 emitter fields (below)
      string  bounce      optional *.trans bounce object ("" = none)
      3 x f32 gravity     drift/accel vec3 [inferred]
      string  mat         particle material (e.g. flare_up, fuse_burn)
      u32     c_flag_a
      11 x f32 c_vec3_and_colours: vec3 + colourA RGBA + colourB RGBA
      u32     c_int       pool-size-like int [inferred]
      4 x f32 c_pair_d + c_pair_e (two authored pairs)
      u8      c_flag_b
      f32     c_last
      string  name_str    usually the TOC name
      string  emit_mesh   sampled-mesh emitter ("", or a *.mesh name)
      u8      has_points  if 1: u32 count, count x 8xf32 sampled
                          points (pos xyz, colour RGBA, value)
    The 41 emitter floats, in file order (field names [inferred] from
    value ranges and ParticleSysAnim cross-matches, see
    docs/milo_animation_format.md SS11):
      [0..4]  reserved (zero in track.milo; junk/world values elsewhere)
      [5,6]   count pair        (panim ch4 keys match these exactly)
      [7..12] emit box corners  (cornerA xyz, cornerB xyz)
      [13,14] life pair         (panim ch3 keys match these exactly)
      [15,16] angle pair A      (radians)
      [17,18] angle pair B      (radians)
      [19,20] velocity pair     (panim ch2 spikes these)
      [21,22] size pair         (panim ch5 keys match these exactly)
      [23,24] spin pair
      [25..40] 4 x RGBA colour stops over particle life
               (panim ch0 matches stop0 @25, ch1 matches stop2 @33)
    """
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    a, b_f32, c = _parse_anim_header(rd)
    tf = parse_transform(rd)
    parent = rd.string()
    subrev = rd.u32()
    flag_a = rd.u8()
    fields = [_r(rd.f32()) for _ in range(41)]
    bounce = rd.string()
    gravity = [_r(rd.f32()) for _ in range(3)]
    mat = rd.string()
    c_flag_a = rd.u32()
    c_first11 = [_r(rd.f32()) for _ in range(11)]
    c_int = rd.u32()
    c_pair_d = [_r(rd.f32()), _r(rd.f32())]
    c_pair_e = [_r(rd.f32()), _r(rd.f32())]
    c_flag_b = rd.u8()
    c_last = _r(rd.f32())
    name_str = rd.string()
    emit_mesh = rd.string()
    has_points = rd.u8()
    points = []
    if has_points:
        cnt = rd.u32()
        if cnt > 100000:
            raise ValueError(f"particle point count {cnt} implausible")
        for _ in range(cnt):
            points.append([_r(rd.f32()) for _ in range(8)])
    if rd.remaining() != 0:
        rd.warn(f"particlesys {rd.remaining()} trailing bytes unparsed")
    return {"rev": rev, "object_base": base, "hdr_a": a,
            "hdr_b_f32": _r(b_f32), "hdr_c": c,
            "transform": public_transform(tf),
            "parent": parent, "subrev": subrev, "flag_a": flag_a,
            "fields": fields, "bounce": bounce, "gravity": gravity,
            "mat": mat, "c_flag_a": c_flag_a, "c_first11": c_first11,
            "c_int": c_int, "c_pair_d": c_pair_d, "c_pair_e": c_pair_e,
            "c_flag_b": c_flag_b, "c_last": c_last,
            "name_str": name_str, "emit_mesh": emit_mesh,
            "has_points": has_points, "points": points,
            "_tf": tf}, rd


def parse_particlesysanim(seg, warnings, ctx):
    """ParticleSysAnim rev3 [proven layout: all 97 ParticleSysAnim
    segments on disc parse exactly to segment end].

    Header: rev3, Object base, Anim header, string target (*.part),
    then six count-prefixed key channels (key times are the last
    float of each key, in anim-frame units):
      ch0: n x (RGBA + time)   -> colour stop0 (fields[25..28])
      ch1: n x (RGBA + time)   -> colour stop2 (fields[33..36])
      ch2: n x (pair + time)   -> velocity pair (fields[19,20])
      string name_str
      ch3: n x (pair + time)   -> life pair (fields[13,14])
      ch4: n x (pair + time)   -> count pair (fields[5,6])
      ch5: n x (pair + time)   -> size pair (fields[21,22])
    Channel->field mapping is [inferred] but cross-validated: the
    first key of ch0/ch1/ch3/ch4/ch5 exactly equals the static field
    values in the targeted ParticleSys for burn_tail_*.part,
    smash_combo_burst.part (see docs/milo_animation_format.md SS11).
    """
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32()
    base = parse_object_base(rd)
    a, b_f32, c = _parse_anim_header(rd)
    target = rd.string()
    chans = []
    for stride in (5, 5, 3):
        cnt = rd.u32()
        if cnt > 100000:
            raise ValueError(f"panim channel count {cnt} implausible")
        chans.append([[_r(rd.f32()) for _ in range(stride)]
                      for _ in range(cnt)])
    name_str = rd.string()
    for stride in (3, 3, 3):
        cnt = rd.u32()
        if cnt > 100000:
            raise ValueError(f"panim channel count {cnt} implausible")
        chans.append([[_r(rd.f32()) for _ in range(stride)]
                      for _ in range(cnt)])
    if rd.remaining() != 0:
        rd.warn(f"particlesysanim {rd.remaining()} trailing bytes")
    return {"rev": rev, "object_base": base, "hdr_a": a,
            "hdr_b_f32": _r(b_f32), "hdr_c": c, "target": target,
            "name_str": name_str, "channels": chans}, rd


def parse_generic(seg, warnings, ctx, typ):
    rd = Reader(seg, warnings, ctx)
    rev = rd.u32() if len(seg) >= 4 else None
    strs = []
    seen = set()
    for _, t, _ in scan_strings(seg):
        if t not in seen and len(t) >= 3:
            seen.add(t); strs.append(t)
    return {"rev": rev, "len": len(seg), "strings": strs[:24],
            "note": f"{typ} body not decoded (generic scan only)"}, rd


def parse_scene(path):
    data = open(path, "rb").read()
    stream, info = decompress_outer(data)
    root = parse_root_dir(stream)
    seg_list = split_segments(stream, root)
    tex_recs = scan_textures(stream)
    tex_by_body_off = {rec["offset"] + 4: rec for rec in tex_recs}
    toc_names = [n for _, n in root["toc"]]
    warnings_all = []
    objects = []
    # root tail
    root_seg = seg_list[0][1]
    root_tail = root_seg[root["toc_end"]:]
    root_tail_j = {
        "len": len(root_tail),
        "subrev_u32": struct.unpack_from("<I", root_tail, 0)[0] if len(root_tail) >= 4 else None,
        "head_u32s": [struct.unpack_from("<I", root_tail, i)[0] for i in range(0, min(24, len(root_tail)), 4)],
        "strings": [t for _, t, _ in scan_strings(root_tail) if len(t) >= 4][:24],
        "note": "Dir subclass tail (PanelDir rev 2 / RndDir rev 8 / etc.); "
                "property lists and external references (metacam.milo, ui.env, "
                "'start'/'ui_enter' anim names) recorded as strings only",
    }
    for idx, (typ, name) in enumerate(root["toc"]):
        off, seg = seg_list[idx + 1]
        ctx = f"{typ} {name!r}"
        w = []
        obj = {"index": idx, "type": typ, "name": name, "stream_offset": off,
               "len": len(seg)}
        try:
            if typ == "Tex":
                rec = tex_by_body_off.get(off)
                if rec is None:
                    rec = manual_tex_rec(stream, off)
                    if rec is not None:
                        tex_by_body_off[off] = rec
                if rec:
                    obj.update({"rev": 10, "width": rec["width"], "height": rec["height"],
                                "bpp": rec["bits"], "filename": rec["filename"],
                                "embedded": rec["embedded"], "mip_count": rec.get("mip_count"),
                                "flags": rec.get("flags")})
                else:
                    rd = Reader(seg, w, ctx); rev = rd.u32(); parse_object_base(rd)
                    wd, ht, bpp = rd.u32(), rd.u32(), rd.u32()
                    obj.update({"rev": rev, "width": wd, "height": ht, "bpp": bpp,
                                "filename": rd.string(), "note": "tex record not in scan (mip/reference?)"})
            elif typ == "Mat":
                j, _ = parse_mat(seg, w, ctx); obj.update(j)
            elif typ == "Mesh":
                j, _ = parse_mesh(seg, w, ctx)
                verts = j.pop("_verts"); wpts = j.pop("_world_pts")
                j["_verts"] = verts; j["_world_pts"] = wpts
                obj.update(j)
            elif typ == "Group":
                j, _ = parse_group(seg, w, ctx, set(toc_names)); obj.update(j)
            elif typ == "Cam":
                j, _ = parse_cam(seg, w, ctx); obj.update(j)
            elif typ == "BandLabel":
                j, _ = parse_bandlabel(seg, w, ctx); obj.update(j)
            elif typ == "BandButton":
                j, _ = parse_bandbutton(seg, w, ctx); obj.update(j)
            elif typ == "Text":
                j, _ = parse_text(seg, w, ctx); obj.update(j)
            elif typ == "TransAnim":
                j, _ = parse_transanim(seg, w, ctx); obj.update(j)
            elif typ == "MatAnim":
                j, _ = parse_matanim(seg, w, ctx); obj.update(j)
            elif typ == "AnimFilter":
                j, _ = parse_animfilter(seg, w, ctx); obj.update(j)
            elif typ == "UIList":
                j, _ = parse_uilist(seg, w, ctx, set(toc_names)); obj.update(j)
            elif typ == "CamShot":
                j, _ = parse_camshot(seg, w, ctx); obj.update(j)
            elif typ == "ParticleSys":
                j, _ = parse_particlesys(seg, w, ctx)
                j.pop("_tf", None); obj.update(j)
            elif typ == "ParticleSysAnim":
                j, _ = parse_particlesysanim(seg, w, ctx); obj.update(j)
            elif typ in ANIM_TYPES:
                # EnvAnim/ParticleSysAnim/MeshAnim/... share the Anim
                # header; bodies are not decoded here (see milo_anim).
                rd = Reader(seg, w, ctx); rev = rd.u32(); base = parse_object_base(rd)
                try:
                    a, b_f32, c = _parse_anim_header(rd)
                    tgt = rd.string()
                except Exception as e:
                    a = b_f32 = c = tgt = None
                    w.append(f"{ctx}: anim header parse failed: {e}")
                strs = []
                seen = set()
                for _, t, _ in scan_strings(seg):
                    if t not in seen and len(t) >= 3:
                        seen.add(t); strs.append(t)
                obj.update({"rev": rev, "object_base": base, "hdr_a": a,
                            "hdr_b_f32": _r(b_f32) if isinstance(b_f32, float) else b_f32,
                            "hdr_c": c, "target": tgt, "len": len(seg),
                            "strings": strs[:24],
                            "note": f"{typ} body not decoded (Anim header + string scan only)"})
            else:
                j, _ = parse_generic(seg, w, ctx, typ); obj.update(j)
        except Exception as e:
            w.append(f"{ctx}: parse failed: {e}")
            obj["parse_error"] = str(e)
        obj["warnings"] = w
        warnings_all.extend(w)
        objects.append(obj)
    # hierarchy from group children
    parent_of = {}
    for o in objects:
        if o["type"] == "Group":
            for ch in o.get("children", []):
                parent_of.setdefault(ch, o["name"])
    for o in objects:
        if "parent" in o and o["type"] in ("Mesh", "Group", "Cam", "BandLabel", "BandButton", "Text"):
            o["group_parent_from_children"] = parent_of.get(o["name"])
    scene = {
        "file": path, "container": {k: info[k] for k in ("magic", "header_size", "chunk_count", "chunk_sizes")},
        "inner_len": len(stream),
        "root": {"type": root["type"], "name": root["name"], "revision": root["revision"],
                 "field_a": root["field_a"], "field_b": root["field_b"],
                 "toc_count": root["count"], "toc_end": root["toc_end"],
                 "tail": root_tail_j},
        "objects": objects,
        "warnings": warnings_all,
        "_stream": stream, "_tex_recs": tex_recs, "_tex_by_off": tex_by_body_off,
    }
    return scene


# ---------------------------------------------------- venue state decoding
# Additive helpers over the parse_scene() result (venue visibility,
# material flags, Environ/Light/LightPreset lighting).

def segment(scene, obj):
    """Raw body bytes of a parsed object."""
    off = obj["stream_offset"]
    return scene["_stream"][off:off + obj["len"]]


def draw_showing(scene, obj):
    """RndDrawable `showing` byte of a Mesh or Group (None if not found).

    The Draw block (u32 rev=3, u8 showing, sphere, order) follows the
    transform (u32 rev=9 + 105 bytes) and the parent string."""
    seg = segment(scene, obj)
    nine = struct.pack("<I", 9)
    i = seg.find(nine)
    while i >= 0:
        j = i + 109
        if j + 4 <= len(seg):
            n, = struct.unpack_from("<I", seg, j)
            k = j + 4 + n
            if n < 64 and k + 5 <= len(seg) and seg[k:k + 4] == b"\x03\0\0\0" and seg[k + 4] in (0, 1):
                return seg[k + 4] == 1
        i = seg.find(nine, i + 1)
    return None


def mat_render_flags(scene, obj):
    """(blend, use_environ, prelit, alpha_cut) of a rev-27 Mat.

    blend: 1 source (opaque), 2 add, 3 source alpha, 4 source alpha
    add, 5 subtract."""
    seg = segment(scene, obj)
    return struct.unpack_from("<I", seg, 13)[0], seg[33] != 0, seg[34] != 0, seg[39] != 0


class _Seq:
    def __init__(self, data, pos=0):
        self.d, self.p = data, pos

    def u32(self):
        v, = struct.unpack_from("<I", self.d, self.p)
        self.p += 4
        return v

    def floats(self, n):
        v = struct.unpack_from("<%df" % n, self.d, self.p)
        self.p += 4 * n
        return list(v)

    def string(self):
        n = self.u32()
        if n > 200 or self.p + n > len(self.d):
            raise ValueError("bad string length")
        v = self.d[self.p:self.p + n].decode("latin1")
        self.p += n
        return v


def parse_eventtrigger(scene, obj):
    """EventTrigger: {event, anims, sounds, show, hide}."""
    q = _Seq(segment(scene, obj), 13)
    event = q.string()
    anims = []
    for _ in range(q.u32()):
        anims.append(q.string())
        q.p += 9
    sounds = [q.string() for _ in range(q.u32())]
    show = [q.string() for _ in range(q.u32())]
    hide = [q.string() for _ in range(q.u32())]
    return {"event": event, "anims": anims, "sounds": sounds, "show": show, "hide": hide}


def parse_environ(scene, obj):
    """Environ: {lights, ambient rgb}."""
    q = _Seq(segment(scene, obj), 13)
    lights = [q.string() for _ in range(q.u32())]
    return {"lights": lights, "ambient": q.floats(3)}


def parse_light(scene, obj):
    """Light: {color rgb, range, type (0 point, 1 directional)}."""
    seg = segment(scene, obj)
    q = _Seq(seg, 122)
    q.string()
    color = q.floats(4)
    rng = q.floats(1)[0]
    return {"color": color[:3], "range": rng, "type": q.u32()}


def parse_lightpreset(scene, obj):
    """LightPreset keyframe Environ/Light state.

    The object ends with the Environ and Light name lists; each
    keyframe stores `u32 n_env, n_env * (ambient rgba, fog start,
    fog end, fog rgba, u8), u32 n_light, n_light * (quat, position,
    colour rgba, range, type)` and its name. Spotlight states are not
    decoded. Returns {envs, lights, keyframes: [{name, hold, fade,
    envs: {name: rgb}, lights: {name: (rgb, position, quat, type)}}]}."""
    seg = segment(scene, obj)
    env_names = {o["name"] for o in scene["objects"] if o["type"] == "Environ"}
    env_names |= {"character.env", "band.env"}
    lists = None
    start = 0
    for i in range(13, len(seg) - 8):
        n, = struct.unpack_from("<I", seg, i)
        if not 0 < n < 40:
            continue
        try:
            q = _Seq(seg, i)
            envs = [q.string() for _ in range(q.u32())]
            if not all(e.endswith((".env", "_light")) or e in env_names for e in envs):
                continue
            lights = [q.string() for _ in range(q.u32())]
            if all(x.endswith(".lit") or x == "curtain" for x in lights):
                lists, start = (envs, lights), i
                break
        except (ValueError, struct.error):
            continue
    if lists is None:
        return None
    envs, lights = lists
    frames = []
    i = begin = 29
    head = struct.pack("<I", len(envs))
    while True:
        i = seg.find(head, i, start)
        if i < 0:
            break
        j = i + 4 + 41 * len(envs)
        if j + 4 + 52 * len(lights) <= start and struct.unpack_from("<I", seg, j)[0] == len(lights):
            q = _Seq(seg, i + 4)
            ev = {}
            for name in envs:
                v = q.floats(10)
                q.p += 1
                ev[name] = v[:3]
            q.u32()
            lv = {}
            for name in lights:
                v = q.floats(12)
                lv[name] = (v[7:10], v[4:7], v[0:4], q.u32())
            hold, fade = struct.unpack_from("<2f", seg, begin)
            frames.append({"hold": hold, "fade": fade, "envs": ev, "lights": lv,
                           "name": q.string()})
            i = begin = q.p
        else:
            i += 1
    return {"envs": envs, "lights": lights, "keyframes": frames}


def jsonable(scene):
    out = {k: v for k, v in scene.items() if not k.startswith("_")}
    # strip private render caches (_verts/_world_pts/_tf) from objects
    objs = []
    for o in out["objects"]:
        oo = {k: v for k, v in o.items() if not k.startswith("_")}
        objs.append(oo)
    out["objects"] = objs
    return out


# ---------------------------------------------------------------- rendering

def _load_font(size_px):
    from PIL import ImageFont
    candidates = [
        "/System/Library/Fonts/Supplemental/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/DejaVuSans.ttf",
    ]
    for c in candidates:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size_px)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=max(8, size_px))
    except Exception:
        return ImageFont.load_default()


_EXT_TEX_CACHE = {}


def _external_tex_image(scene_file, tex_name):
    """Search neighbouring image milos for an embedded Tex named tex_name.

    External textures in this disc live in files such as
    ``<tree>/ui/image/og/eng/gen/setlist_top.milo_ps2`` next to the UI milos
    under ``<tree>/ui/gen/``.  Candidates are milo files under an ``image/``
    tree near the scene file whose stem matches (or is a prefix of) the
    texture stem -- e.g. ``loading_word_gw2.tex`` lives in
    ``loading_word.milo_ps2``.  Returns a PIL image or None (cached).
    """
    import glob as _glob
    from PIL import Image
    if tex_name in _EXT_TEX_CACHE:
        return _EXT_TEX_CACHE[tex_name]
    stem = os.path.splitext(os.path.basename(tex_name))[0].lower()
    here = os.path.dirname(os.path.abspath(scene_file))
    ancestors = []
    p = here
    for _ in range(4):
        ancestors.append(p)
        p = os.path.dirname(p)
    candidates = []
    seen = set()
    for anc in ancestors:
        for pat in (os.path.join(anc, "image", "**", "gen", "*.milo_ps2"),
                    os.path.join(anc, "*", "image", "**", "gen", "*.milo_ps2")):
            for cand in _glob.glob(pat, recursive=True):
                if cand in seen:
                    continue
                seen.add(cand)
                fstem = os.path.splitext(os.path.basename(cand))[0].lower()
                if fstem == stem or stem.startswith(fstem) or fstem.startswith(stem):
                    candidates.append(cand)
    result = None
    # prefer English (eng) variants over other localisations
    candidates.sort(key=lambda c: (0 if "/eng/" in c.replace(os.sep, "/") else 1, c))
    for cand in candidates:
        try:
            sub = parse_scene(cand)
        except Exception:
            continue
        img = _tex_image_for(sub, tex_name, _depth=1)
        if img is not None:
            result = img
            break
    if result is None:
        # second pass: TOC scan of neighbouring image/texture milos
        # (handles stem mismatches such as youwin.tex in you_rock.milo_ps2)
        extra = []
        seen2 = set(seen)
        for anc in ancestors:
            for pat in (os.path.join(anc, "image", "**", "gen", "*.milo_ps2"),
                        os.path.join(anc, "*", "image", "**", "gen", "*.milo_ps2"),
                        os.path.join(anc, "textures", "**", "gen", "*.milo_ps2"),
                        os.path.join(anc, "*", "textures", "**", "gen", "*.milo_ps2")):
                for cand in _glob.glob(pat, recursive=True):
                    if cand not in seen2:
                        seen2.add(cand); extra.append(cand)
        extra.sort(key=lambda c: (0 if "/eng/" in c.replace(os.sep, "/") else 1, c))
        for cand in extra:
            try:
                _stream, _info = decompress_outer(open(cand, "rb").read())
                _root = parse_root_dir(_stream)
                if tex_name not in [n for _t, n in _root["toc"]]:
                    continue
                sub = parse_scene(cand)
            except Exception:
                continue
            img = _tex_image_for(sub, tex_name, _depth=1)
            if img is not None:
                result = img
                break
    _EXT_TEX_CACHE[tex_name] = result
    return result


def _tex_image_for(scene, tex_name, _depth=0):
    """PIL image for a TOC Tex name (e.g. 'splash_poster.tex'), or None."""
    from PIL import Image
    stream = scene["_stream"]
    for o in scene["objects"]:
        if o["type"] == "Tex" and o["name"] == tex_name and o.get("embedded"):
            rec = scene["_tex_by_off"].get(o["stream_offset"])
            if rec is None:
                continue
            w, h, rgba = decode_texture(stream, rec)
            return Image.frombytes("RGBA", (w, h), rgba)
    # fallback: match by filename stem
    stem = os.path.splitext(os.path.basename(tex_name))[0].lower()
    for o in scene["objects"]:
        if o["type"] == "Tex" and o.get("embedded"):
            if os.path.splitext(os.path.basename(o.get("filename", "")))[0].lower() == stem:
                rec = scene["_tex_by_off"].get(o["stream_offset"])
                if rec:
                    w, h, rgba = decode_texture(stream, rec)
                    return Image.frombytes("RGBA", (w, h), rgba)
    if _depth == 0 and globals().get("_ALLOW_EXTERNAL_TEX", True):
        return _external_tex_image(scene["file"], tex_name)
    return None


def _tiled_tex(img, uv_min, uv_max):
    """Tile texture so UV range [uv_min,uv_max] is covered; return (img, offset_uv)."""
    x0 = int(math.floor(uv_min[0])); x1 = int(math.ceil(uv_max[0]))
    y0 = int(math.floor(uv_min[1])); y1 = int(math.ceil(uv_max[1]))
    if (x0, y0, x1, y1) == (0, 0, 1, 1):
        return img, (0.0, 0.0)
    nx = min(max(x1 - x0, 1), 8); ny = min(max(y1 - y0, 1), 8)
    tw, th = img.size
    from PIL import Image
    big = Image.new("RGBA", (nx * tw, ny * th))
    for ty in range(ny):
        for tx in range(nx):
            big.paste(img, (tx * tw, ty * th))
    return big, (float(x0), float(y0))


_ALLOW_EXTERNAL_TEX = True


def render_scene(scene, out_path, width=1280, height=960, bounds="default", bg=None,
                 allow_external_tex=True, project="ortho"):
    global _ALLOW_EXTERNAL_TEX
    _ALLOW_EXTERNAL_TEX = allow_external_tex
    from PIL import Image, ImageDraw
    warnings = []
    mats = {o["name"]: o for o in scene["objects"] if o["type"] == "Mat"}
    meshes = [o for o in scene["objects"] if o["type"] == "Mesh"]
    if not meshes:
        warnings.append("no Mesh objects in file; render will contain text only (if any)")
    # bounds in world (X,Z)
    if bounds == "auto":
        pts = []
        for m in meshes:
            pts.extend(m.get("_world_pts", []))
        if pts:
            xs = [p[0] for p in pts]; zs = [p[2] for p in pts]
            x0, x1 = min(xs), max(xs); z0, z1 = min(zs), max(zs)
            mx = (x1 - x0) * 0.03 + 1; mz = (z1 - z0) * 0.03 + 1
            bx = (x0 - mx, x1 + mx); bz = (z0 - mz, z1 + mz)
        else:
            bx, bz = (-320, 320), (-240, 240)
    elif bounds == "cam":
        cam = next((o for o in scene["objects"] if o["type"] == "Cam"), None)
        if cam and cam.get("tail_floats"):
            fov = cam["tail_floats"][2]
            t = cam["transform"]["world"]["translation"]
            dist = abs(0 - t[1]) or 768.0
            hh = 2 * dist * math.tan(fov / 2)
            bx = (-hh * 2 / 3, hh * 2 / 3); bz = (-hh / 2, hh / 2)
            # portrait/landscape: width from aspect of output instead
            aspect = width / height
            bx = (-hh * aspect / 2, hh * aspect / 2); bz = (-hh / 2, hh / 2)
        else:
            warnings.append("no Cam in file; --bounds cam fell back to default 640x480")
            bx, bz = (-320, 320), (-240, 240)
    else:
        bx, bz = (-320, 320), (-240, 240)
    bw = bx[1] - bx[0] or 1; bh = bz[1] - bz[0] or 1
    scale = min(width / bw, height / bh)
    ox = (width - bw * scale) / 2; oy = (height - bh * scale) / 2

    # perspective camera (optional): X=right, Y=forward, Z=up columns
    cam_cols = None; cam_focal = None; cam_near = 0.0
    if project == "perspective":
        cam = next((o for o in scene["objects"] if o["type"] == "Cam"), None)
        if cam is not None:
            cols = ((cam.get("transform") or {}).get("world") or {}).get("columns")
            if cols and cam.get("tail_floats"):
                cam_cols = cols
                fov = float(cam["tail_floats"][2])
                cam_focal = (height / 2) / math.tan(fov / 2) if fov > 0 else height
                cam_near = float(cam["tail_floats"][0])
            else:
                warnings.append("perspective requested but Cam has no usable transform/tail")
        else:
            warnings.append("perspective requested but file has no Cam; using ortho")

    def cam_depth(p):
        if cam_cols is None:
            return p[1]
        rel = [p[i] - cam_cols[3][i] for i in range(3)]
        return sum(rel[i] * cam_cols[1][i] for i in range(3))

    def proj(p):
        if cam_cols is not None:
            rel = [p[i] - cam_cols[3][i] for i in range(3)]
            cx = sum(rel[i] * cam_cols[0][i] for i in range(3))
            cy = sum(rel[i] * cam_cols[2][i] for i in range(3))
            depth = sum(rel[i] * cam_cols[1][i] for i in range(3))
            if depth <= 0.01:
                depth = 0.01
            return (width / 2 + cx / depth * cam_focal,
                    height / 2 - cy / depth * cam_focal)
        return (ox + (p[0] - bx[0]) * scale, oy + (bz[1] - p[2]) * scale)

    if bg is None:
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    else:
        canvas = Image.new("RGBA", (width, height), bg)

    # collect triangles with depth (world Y; camera at -Y looking +Y, far = larger Y)
    mesh_by_name = {m["name"]: m for m in meshes}
    # draw-order tiebreak: DFS tree order through Group child lists
    # (e.g. ss_paper.view lists ss_bigwall first, then setlist pages).
    tree_order = {}
    _counter = [0]
    _visited = set()
    _by_name = {o["name"]: o for o in scene["objects"]}
    _child_of = set()
    for o in scene["objects"]:
        if o["type"] == "Group":
            _child_of.update(o.get("children") or [])
    def _dfs(name):
        if name in _visited or name not in _by_name:
            return
        _visited.add(name)
        node = _by_name[name]
        if node["type"] == "Mesh":
            tree_order[name] = _counter[0]; _counter[0] += 1
        if node["type"] == "Group":
            for ch in node.get("children") or []:
                _dfs(ch)
    for o in scene["objects"]:
        if o["name"] not in _child_of:
            _dfs(o["name"])
    for o in scene["objects"]:  # orphans in cycles / unlisted
        _dfs(o["name"])
    tris = []
    for mi, m in enumerate(meshes):
        verts = m.get("_verts") or []
        wpts = m.get("_world_pts") or []
        idx = m.get("indices") or []
        if not verts or not idx:
            # vc=0 meshes borrow geometry from their rep mesh (same file),
            # keeping their own transform/material (proven pattern for
            # setlist pages, venue banners, stickers/flyers, ...).
            rep = mesh_by_name.get(m.get("rep_name") or "")
            if rep is not None and (rep.get("_verts") or []):
                verts = rep.get("_verts") or []
                idx = rep.get("indices") or []
                cols = ((m.get("transform") or {}).get("world") or {}).get("columns")
                if cols:
                    wpts = [_apply(cols, tuple(v[0:3])) for v in verts]
                else:
                    wpts = rep.get("_world_pts") or []
            if not verts or not idx:
                warnings.append(f"{m['name']}: no vertices/indices to render")
                continue
        mat = mats.get(m.get("material"))
        tex_name = mat.get("texture") if mat else None
        uv_scale = (mat.get("uv_scale_inferred") if mat else None) or [1, 1]
        try:
            usx, usy = float(uv_scale[0]), float(uv_scale[1])
            if usx <= 0 or usy <= 0:
                usx, usy = 1.0, 1.0
        except Exception:
            usx, usy = 1.0, 1.0
        uvs = [(v[10] * usx, v[11] * usy) for v in verts]
        order = tree_order.get(m["name"], 10000 + mi)
        for ti in range(0, len(idx) - 2, 3):
            tri = idx[ti:ti + 3]
            if max(tri) >= len(verts):
                continue
            depth = sum(cam_depth(wpts[i]) for i in tri) / 3
            tris.append((depth, order, m, tri, wpts, verts, uvs, mat, tex_name))
    tris.sort(key=lambda t: (-round(t[0], 3), t[1]))

    tex_cache = {}
    for depth, mi, m, tri, wpts, verts, uvs, mat, tex_name in tris:
        spts = [proj(wpts[i]) for i in tri]
        xs = [p[0] for p in spts]; ys = [p[1] for p in spts]
        x0 = max(0, int(math.floor(min(xs)))); x1 = min(width - 1, int(math.ceil(max(xs))))
        y0 = max(0, int(math.floor(min(ys)))); y1 = min(height - 1, int(math.ceil(max(ys))))
        if x1 < x0 or y1 < y0:
            continue
        bw_px = x1 - x0 + 1; bh_px = y1 - y0 + 1
        # texture (with mat tint / black-mask heuristic)
        if tex_name and tex_name in tex_cache:
            base_img, uv_off, uv_scale_img = tex_cache[tex_name]
        elif tex_name:
            img = _tex_image_for(scene, tex_name)
            if img is None:
                warnings.append(f"{m['name']}: material {m.get('material')!r} texture "
                                f"{tex_name!r} not embedded in this file (external?)")
                img = Image.new("RGBA", (4, 4), (128, 128, 128, 255))
            base_img, uv_off = img, (0.0, 0.0)
            tex_cache[tex_name] = (base_img, uv_off, None)
        else:
            base_img, uv_off = Image.new("RGBA", (4, 4), (128, 128, 128, 255)), (0.0, 0.0)
            if tex_name is None and mat is not None:
                pass
        # vertex color (average of triangle)
        vc = [sum(verts[i][6 + c] for i in tri) / 3 for c in range(4)]
        # mat color_a tint
        ca = (mat.get("color_a_f32_17_32") if mat else None) or [1, 1, 1, 1]
        # build per-triangle tinted texture (cached by rounded tint + tex)
        tint = tuple(round(float(min(1.0, max(0.0, vc[c]))) * float(min(1.0, max(0.0, ca[c]))), 3) for c in range(4))
        tkey = (tex_name, tint, base_img.size)
        if tkey in tex_cache:
            tex_img = tex_cache[tkey]
        else:
            tex_img = base_img.copy()
            px = tex_img.load()
            tw, th = tex_img.size
            # black-mask heuristic: opaque pixels all black -> use mat color as fg
            # (sampled cheaply on a downscale)
            sample = tex_img.resize((max(1, tw // 8), max(1, th // 8)))
            sp = list(sample.get_flattened_data()) if hasattr(sample, "get_flattened_data") \
                else list(sample.getdata())
            opaque = [p for p in sp if p[3] > 40]
            is_black_mask = opaque and all(p[0] < 8 and p[1] < 8 and p[2] < 8 for p in opaque)
            use_fg = is_black_mask and (ca[0] or ca[1] or ca[2])
            if use_fg:
                fg = tuple(int(255 * min(1.0, max(0.0, float(c)))) for c in ca[:3])
                for yy in range(th):
                    for xx in range(tw):
                        r, g, b, a = px[xx, yy]
                        if a:
                            px[xx, yy] = (fg[0], fg[1], fg[2], int(a * tint[3]))
            else:
                for yy in range(th):
                    for xx in range(tw):
                        r, g, b, a = px[xx, yy]
                        px[xx, yy] = (int(r * tint[0]), int(g * tint[1]), int(b * tint[2]), int(a * tint[3]))
            tex_cache[tkey] = tex_img
        # tiling for UVs outside [0,1]
        tri_uvs = [uvs[i] for i in tri]
        umin = (min(u[0] for u in tri_uvs), min(u[1] for u in tri_uvs))
        umax = (max(u[0] for u in tri_uvs), max(u[1] for u in tri_uvs))
        if umin[0] < -0.01 or umin[1] < -0.01 or umax[0] > 1.01 or umax[1] > 1.01:
            timg, toff = _tiled_tex(tex_img, umin, umax)
        else:
            timg, toff = tex_img, (0.0, 0.0)
        tw, th = timg.size
        tpts = [((u[0] - toff[0]) * tw, (u[1] - toff[1]) * th) for u in tri_uvs]
        # affine screen->tex: solve using triangle points (absolute coords)
        (sx0, sy0), (sx1, sy1), (sx2, sy2) = spts
        (tx0, ty0), (tx1, ty1), (tx2, ty2) = tpts
        det = (sx1 - sx0) * (sy2 - sy0) - (sx2 - sx0) * (sy1 - sy0)
        if abs(det) < 1e-9:
            continue
        # tex = A * screen + C,  A = T * S^-1  (S,T are triangle edge matrices)
        a_ = ((tx1 - tx0) * (sy2 - sy0) - (tx2 - tx0) * (sy1 - sy0)) / det
        b_ = (-(tx1 - tx0) * (sx2 - sx0) + (tx2 - tx0) * (sx1 - sx0)) / det
        d_ = ((ty1 - ty0) * (sy2 - sy0) - (ty2 - ty0) * (sy1 - sy0)) / det
        e_ = (-(ty1 - ty0) * (sx2 - sx0) + (ty2 - ty0) * (sx1 - sx0)) / det
        # Pillow AFFINE data maps output->input in output-image coords.
        # Output here is the bbox crop; crop pixel (px,py) = canvas (px+x0, py+y0).
        c_ = tx0 - (a_ * (sx0 - x0) + b_ * (sy0 - y0))
        f_ = ty0 - (d_ * (sx0 - x0) + e_ * (sy0 - y0))
        rendered = timg.transform((bw_px, bh_px), Image.AFFINE, (a_, b_, c_, d_, e_, f_),
                                  resample=Image.BILINEAR)
        mask = Image.new("L", (bw_px, bh_px), 0)
        md = ImageDraw.Draw(mask)
        md.polygon([(x - x0, y - y0) for x, y in spts], fill=255)
        # multiply alpha by mask
        ra = rendered.split()[3]
        from PIL import ImageChops
        rendered.putalpha(ImageChops.multiply(ra, mask))
        crop = canvas.crop((x0, y0, x1 + 1, y1 + 1))
        crop.alpha_composite(rendered)
        canvas.paste(crop, (x0, y0))

    # text overlays (approximate)
    draw = ImageDraw.Draw(canvas)
    for o in scene["objects"]:
        if o["type"] not in ("Text", "BandLabel", "BandButton"):
            continue
        txt = o.get("text")
        if not txt:
            continue
        tf = o.get("transform") or {}
        world_m = tf.get("world") or {}
        local_m = tf.get("local") or {}
        # some objects have an all-zero cached world matrix (e.g. duplicate
        # HUD messages); fall back to the local matrix then.
        def _mag(m, k):
            v = m.get(k) or [0, 0, 0]
            return math.sqrt(sum(float(x) ** 2 for x in v))
        use_world = _mag(world_m, "z_axis") > 0 or _mag(world_m, "x_axis") > 0
        mat_m = world_m if use_world else local_m
        world = mat_m.get("translation") or [0, 0, 0]
        zmag = _mag(mat_m, "z_axis") or 1.0
        px, py = proj((world[0], world[1], world[2]))
        # colour / size (all approximate; see docs/milo_scene_graph.md)
        col = (255, 255, 255, 255); size_world = 20.0
        tail = o.get("tail") or {}
        if o["type"] == "BandLabel":
            c = (tail.get("color_rgba_at_49") or [1, 1, 1, 1])
            col = tuple(int(255 * min(1, max(0, float(x)))) for x in c)
            # glyph height ~ tail scale * |Z axis| * nominal 18 (inferred)
            size_world = float(tail.get("f32_at_12_scale") or 1) * zmag * 18.0
        elif o["type"] == "Text":
            c = tail.get("color_rgba") or [1, 1, 1, 1]
            col = tuple(int(255 * min(1, max(0, float(x)))) for x in c)
            s = tail.get("float8_size_inferred")
            # e.g. song.text: float8=1, |Z|=22 -> 22; list_song: 25*1 -> 25
            size_world = (float(s) if s else 1.0) * zmag
        elif o["type"] == "BandButton":
            size_world = float(tail.get("f32_at_8_h") or 15) * float(tail.get("f32_at_12") or 1) * zmag
        size_px = max(8, int(size_world * scale))
        font = _load_font(size_px)
        # wrap multi-word labels to their box width when known
        box_w_world = None
        if o["type"] == "BandLabel":
            box_w_world = float(tail.get("f32_at_4_w") or 0) * (_mag(mat_m, "x_axis") or 1.0)
        elif o["type"] == "Text":
            fl = tail.get("floats") or []
            if len(fl) > 4 and float(fl[4]) > 0:
                box_w_world = float(fl[4]) * (_mag(mat_m, "x_axis") or 1.0)
        lines = [txt]
        if box_w_world and " " in txt:
            max_w = box_w_world * scale
            lines = []
            cur = ""
            for word in txt.split():
                trial = (cur + " " + word).strip()
                try:
                    wlen = draw.textlength(trial, font=font)
                except Exception:
                    wlen = len(trial) * size_px * 0.5
                if cur and wlen > max_w:
                    lines.append(cur); cur = word
                else:
                    cur = trial
            if cur:
                lines.append(cur)
        line_h = size_px * 1.25
        y_start = py - (len(lines) - 1) * line_h / 2
        for li, line in enumerate(lines):
            try:
                draw.text((px, y_start + li * line_h), line, font=font, fill=col, anchor="mm")
            except Exception:
                draw.text((px, y_start + li * line_h), line, font=font, fill=col[:3])
        if "_" in txt and " " not in txt:
            warnings.append(f"{o['name']}: text {txt!r} looks like a localisation token, "
                            "drawn verbatim (approximate)")
    canvas.save(out_path)
    return warnings


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", metavar="OUT", help="write JSON dump (single file, or '-' for stdout)")
    ap.add_argument("--render", metavar="OUT.png", help="render orthographic PNG (single file)")
    ap.add_argument("--size", default="1280x960", help="render size WxH (default 1280x960 = 2x the 640x480 UI space)")
    ap.add_argument("--bounds", default="default", choices=["default", "auto", "cam"],
                    help="world X/Z bounds: default 640x480 centred on origin, auto from meshes, cam from Cam fov")
    ap.add_argument("--background", default=None, help="background colour name/hex (default transparent)")
    ap.add_argument("--no-external-tex", action="store_true",
                    help="do not search neighbouring image milos for textures not embedded in the file")
    ap.add_argument("--project", default="ortho", choices=["ortho", "perspective"],
                    help="projection (perspective uses the first Cam in the file; texture interpolation is affine-approximate)")
    args = ap.parse_args(argv)
    if (args.json or args.render) and len(args.files) > 1 and args.json != "-":
        ap.error("--json/--render take a single file (use one invocation per file)")
    width, height = (int(x) for x in args.size.lower().split("x"))
    bg = None
    if args.background:
        from PIL import ImageColor
        bg = ImageColor.getrgb(args.background)
        if len(bg) == 3:
            bg = bg + (255,)
    status = 0
    import contextlib
    _stdout_ap = contextlib.redirect_stdout(sys.stderr) if args.json == "-" else contextlib.nullcontext()
    _stdout_ap.__enter__()
    try:
        return _main_loop(args, width, height, bg)
    finally:
        _stdout_ap.__exit__(None, None, None)


def _main_loop(args, width, height, bg):
    status = 0
    for path in args.files:
        try:
            scene = parse_scene(path)
        except Exception as e:
            print(f"{path}: error: {e}", file=sys.stderr)
            status = 1
            continue
        root = scene["root"]
        print(f"{os.path.basename(path)}: dir={root['type']}({root['name']}) "
              f"objects={len(scene['objects'])} warnings={len(scene['warnings'])}")
        for o in scene["objects"]:
            extra = ""
            if o["type"] == "Mesh":
                extra = (f"mat={o.get('material')} parent={o.get('parent')!r} "
                         f"vc={o.get('vertex_count')} fc={o.get('face_count')} "
                         f"world_bounds={o.get('world_bounds')}")
            elif o["type"] == "Group":
                extra = f"parent={o.get('parent')!r} children={o.get('children')}"
            elif o["type"] == "Mat":
                extra = f"texture={o.get('texture')!r} color_a={o.get('color_a_f32_17_32')}"
            elif o["type"] in ("Text", "BandLabel", "BandButton"):
                extra = f"text={o.get('text')!r} font={o.get('font')!r} parent={o.get('parent')!r}"
            elif o["type"] == "Tex":
                extra = f"{o.get('width')}x{o.get('height')} {o.get('bpp')}bpp {o.get('filename')!r}"
            print(f"  {o['type']} {o['name']} rev={o.get('rev')} len={o['len']} {extra}")
            for w in o.get("warnings", []):
                print(f"    warning: {w}")
        if args.json:
            text = json.dumps(jsonable(scene), indent=1)
            if args.json == "-":
                sys.__stdout__.write(text + "\n")
            else:
                with open(args.json, "w") as fh:
                    fh.write(text)
                print(f"  json -> {args.json}")
        if args.render:
            rw = render_scene(scene, args.render, width=width, height=height,
                              bounds=args.bounds, bg=bg,
                              allow_external_tex=not args.no_external_tex,
                              project=args.project)
            print(f"  render -> {args.render} ({width}x{height}, bounds={args.bounds})")
            for w in rw:
                print(f"    render-warning: {w}")
    return status


if __name__ == "__main__":
    sys.exit(main())
