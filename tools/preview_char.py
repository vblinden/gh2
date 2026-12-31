#!/usr/bin/env python3
"""Offline software preview of the baked character rigs.

Runs tools/build_char_art.py's collect() (the exact data that is baked
into ui.bin), poses a rig with a clip at a phase using the same maths
as port/src/char_stage.blood, and writes a PNG contact sheet showing
each rig from the front and from the back.  Writes nothing else.

  tools/preview_char.py OUT.png [--rig SUBSTR ...] [--clip NAME]
      [--phase 0.0..1.0] [--size W H] [--cols N] [--head]
"""
import argparse
import math
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_char_art as bca  # noqa: E402
import build_ui_assets as bui  # noqa: E402
import milo_char  # noqa: E402

IDENT = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]


def mul(a, b):
    out = [0.0] * 12
    for i in range(3):
        for j in range(3):
            out[j * 3 + i] = (a[i] * b[j * 3] + a[3 + i] * b[j * 3 + 1]
                              + a[6 + i] * b[j * 3 + 2])
        out[9 + i] = (a[i] * b[9] + a[3 + i] * b[10] + a[6 + i] * b[11]
                      + a[9 + i])
    return out


def quat_mat(q):
    n = math.sqrt(sum(c * c for c in q))
    if n < 1e-6:
        return IDENT[:9]
    x, y, z, w = (c / n for c in q)
    return [1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w),
            2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w),
            2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]


def axis_mat(axis, a):
    c, s = math.cos(a), math.sin(a)
    if axis == 0:
        return [1, 0, 0, 0, c, s, 0, -s, c]
    if axis == 1:
        return [c, 0, -s, 0, 1, 0, s, 0, c]
    return [c, s, 0, -s, c, 0, 0, 0, 1]


def sample(keys, t):
    if len(keys) == 1:
        return keys[0]
    x = min(max(t, 0.0), 1.0) * (len(keys) - 1)
    i = min(int(x), len(keys) - 2)
    f = x - i
    return [a + (b - a) * f for a, b in zip(keys[i], keys[i + 1])]


def keys_of(packer, t):
    """Dequantise one track the way gh.charart.track_key_in does."""
    off, n, buf = t["data_off"], t["key_count"], packer.key_buf
    if t["type"] == milo_char.CH_POS:
        return [struct.unpack_from("<3f", buf, off + 12 * k)
                for k in range(n)]
    if t["type"] == milo_char.CH_QUAT:
        return [[c / 32767.0 for c in struct.unpack_from("<4h", buf, off + 8 * k)]
                for k in range(n)]
    return [[struct.unpack_from("<h", buf, off + 2 * k)[0] / 1638.4]
            for k in range(n)]


def pose(packer, rig, clip_ids, phase):
    """World matrix per rig-local bone."""
    s = rig["bone_start"]
    bones = packer.bones[s:s + rig["bone_count"]]
    locals_ = [list(b["local"]) for b in bones]
    by_base = {}
    for i, bn in enumerate(rig["bone_names"]):
        by_base.setdefault(bca.bone_base(bn), i)
    clips = packer.stats["clips"]
    tracks = packer.stats["tracks"]
    for cid in clip_ids:
        c = clips[cid]
        for t in tracks[c["track_start"]:c["track_start"] + c["track_count"]]:
            b = by_base.get(t["bone"], -1)
            if b < 0:
                continue
            v = sample(keys_of(packer, t), phase)
            m = locals_[b]
            if t["type"] == milo_char.CH_POS:
                m[9:12] = v[:3]
            elif t["type"] == milo_char.CH_QUAT:
                m[0:9] = quat_mat(v)
            elif milo_char.CH_ROTX <= t["type"] <= milo_char.CH_ROTZ:
                m[0:9] = axis_mat(t["type"] - milo_char.CH_ROTX, v[0])
    worlds = []
    for i, b in enumerate(bones):
        p = b["parent"]
        worlds.append(mul(worlds[p], locals_[i]) if 0 <= p < i else locals_[i])
    return worlds


def skinned(packer, rig, worlds, hand):
    """Yield (mesh, [(pos, normal, u, v)], indices)."""
    for m in packer.meshes[rig["mesh_start"]:
                           rig["mesh_start"] + rig["mesh_count"]]:
        if m["variant"] not in (bca.HAND_NONE, hand):
            continue
        skins = []
        for slot in range(4):
            p = m["palette"][slot]
            skins.append(mul(worlds[p], m["offset_mats"][slot])
                         if 0 <= p < len(worlds) else None)
        out = []
        for vi in range(m["vert_start"], m["vert_start"] + m["vert_count"]):
            rec = struct.unpack_from("<3f4b2f4B", packer.vert_buf,
                                     vi * bca.VERTEX_STRIDE)
            x, y, z = rec[0:3]
            nx, ny, nz = (c / 127.0 for c in rec[3:6])
            u, v = rec[7:9]
            pos = [0.0, 0.0, 0.0]
            nrm = [0.0, 0.0, 0.0]
            wsum = 0.0
            for slot in range(4):
                w = rec[9 + slot] / 255.0
                k = skins[slot]
                if w > 0 and k is not None:
                    for r in range(3):
                        d = k[r] * nx + k[3 + r] * ny + k[6 + r] * nz
                        pos[r] += w * (k[r] * x + k[3 + r] * y + k[6 + r] * z
                                       + k[9 + r])
                        nrm[r] += w * d
                    wsum += w
            if wsum <= 0:
                pos, nrm = [x, y, z], [nx, ny, nz]
            out.append((pos, nrm, u, v))
        ib = packer.index_buf[m["index_start"] * 2:
                              (m["index_start"] + m["index_count"]) * 2]
        yield m, out, struct.unpack(f"<{m['index_count']}H", ib)


def shade(nx, ny, nz):
    """shade_for_normal_milo."""
    nx, ny, nz = nx, nz, -ny
    ln = math.sqrt(nx * nx + ny * ny + nz * nz)
    if ln < 1e-6:
        return 0.86
    ux, uy, uz = nx / ln, ny / ln, nz / ln
    d = max(0.0, ux * -0.35 + uy * 0.75 + uz * 0.55)
    rim = -uz * 0.10 if uz < 0 else 0.0
    return min(1.0, 0.86 + 0.24 * d + rim)


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.rgb = bytearray(bytes((48, 52, 60)) * (w * h))

    def draw(self, tris, ox, oy, pw, ph):
        zb = [1e30] * (pw * ph)
        for (a, b, c, tex, masked) in tris:
            area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(area) < 1e-9:
                continue
            x0 = max(0, int(math.floor(min(a[0], b[0], c[0]))))
            x1 = min(pw - 1, int(math.ceil(max(a[0], b[0], c[0]))))
            y0 = max(0, int(math.floor(min(a[1], b[1], c[1]))))
            y1 = min(ph - 1, int(math.ceil(max(a[1], b[1], c[1]))))
            for y in range(y0, y1 + 1):
                py = y + 0.5
                for x in range(x0, x1 + 1):
                    px = x + 0.5
                    w0 = ((c[0] - b[0]) * (py - b[1])
                          - (c[1] - b[1]) * (px - b[0])) / area
                    w1 = ((a[0] - c[0]) * (py - c[1])
                          - (a[1] - c[1]) * (px - c[0])) / area
                    w2 = 1.0 - w0 - w1
                    if w0 < 0 or w1 < 0 or w2 < 0:
                        continue
                    z = w0 * a[2] + w1 * b[2] + w2 * c[2]
                    if z >= zb[y * pw + x]:
                        continue
                    g = w0 * a[5] + w1 * b[5] + w2 * c[5]
                    if tex is None:
                        r, gg, bb, al = 255, 0, 255, 255
                    else:
                        tw, th, rec = tex
                        u = w0 * a[3] + w1 * b[3] + w2 * c[3]
                        v = w0 * a[4] + w1 * b[4] + w2 * c[4]
                        tx = int(math.floor(u * tw)) % tw
                        ty = int(math.floor(v * th)) % th
                        p = rec[1024 + ty * tw + tx] * 4
                        r, gg, bb, al = rec[p], rec[p + 1], rec[p + 2], rec[p + 3]
                    if masked and al < 128:
                        continue
                    zb[y * pw + x] = z
                    o = ((oy + y) * self.w + ox + x) * 3
                    self.rgb[o] = int(r * g)
                    self.rgb[o + 1] = int(gg * g)
                    self.rgb[o + 2] = int(bb * g)

    def save(self, path):
        def chunk(t, d):
            return (struct.pack(">I", len(d)) + t + d
                    + struct.pack(">I", zlib.crc32(t + d)))
        raw = bytearray()
        for y in range(self.h):
            raw.append(0)
            raw += self.rgb[y * self.w * 3:(y + 1) * self.w * 3]
        with open(path, "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h,
                                                  8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
                     + chunk(b"IEND", b""))


def render_cell(canvas, packer, rig, clip_ids, phase, ox, oy, w, h, head):
    """Front view in the left half, back view in the right half."""
    worlds = pose(packer, rig, clip_ids, phase)
    hand = packer.stats["clips"][clip_ids[0]]["hand"] if clip_ids else 0
    meshes = list(skinned(packer, rig, worlds, hand))
    pts = [v[0] for _m, vs, _i in meshes for v in vs]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    if head:
        names = rig["bone_names"]
        k = next(i for i, n in enumerate(names)
                 if bca.bone_base(n) == "bone_head")
        cx, cy, cz = worlds[k][9:12]
        cz += 4.0
        span_x = span_z = 22.0
    else:
        cx, cz = (lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2
        span_x, span_z = hi[0] - lo[0], hi[2] - lo[2]
    half = w // 2
    scale = min((half - 6) / max(span_x, 1.0), (h - 6) / max(span_z, 1.0))
    for side, sign in ((0, -1.0), (1, 1.0)):
        tris = []
        for m, vs, idx in meshes:
            tex = None
            if m["tex_id"] >= 0:
                tw, th, rec, _a = packer.tex_records[m["tex_id"]]
                tex = (tw, th, rec)
            proj = []
            for pos, nrm, u, v in vs:
                proj.append((half / 2 + sign * (pos[0] - cx) * scale,
                             h / 2 - (pos[2] - cz) * scale,
                             sign * pos[1], u, v, shade(*nrm)))
            for i in range(0, len(idx) - 2, 3):
                tris.append((proj[idx[i]], proj[idx[i + 1]], proj[idx[i + 2]],
                             tex, bool(m["flags"] & 1)))
        canvas.draw(tris, ox + side * half, oy, half, h)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--rig", nargs="*", default=[])
    ap.add_argument("--clip", default=None,
                    help="clip name (CLIP_NAMES); default the rig's first")
    ap.add_argument("--phase", type=float, default=0.3)
    ap.add_argument("--size", nargs=2, type=int, default=[360, 320])
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--head", action="store_true", help="head close-up")
    ap.add_argument("--bind", action="store_true", help="bind pose")
    args = ap.parse_args()
    packer = bca.collect(bui.find_expanded())
    rigs = [(i, r) for i, r in enumerate(packer.rigs)
            if not args.rig or any(s in r["name"] for s in args.rig)]
    names = [c["name"] for c in packer.stats["clips"]]
    w, h = args.size
    cols = min(args.cols, len(rigs))
    rows = (len(rigs) + cols - 1) // cols
    canvas = Canvas(cols * w, rows * h)
    for n, (ri, rig) in enumerate(rigs):
        bound = [b["clip"] for b in packer.bindings if b["rig"] == ri]
        if args.bind:
            clip_ids = []
        elif args.clip:
            clip_ids = [names.index(args.clip)]
        else:
            clip_ids = bound[:1]
        if clip_ids and rig["role"] == bca.ROLE_GUITARIST:
            clip_ids = clip_ids + [names.index("gtr_strum"),
                                   names.index("gtr_fret")]
        render_cell(canvas, packer, rig, clip_ids, args.phase,
                    (n % cols) * w, (n // cols) * h, w, h, args.head)
        print(f"cell {n}: {rig['name']}")
    canvas.save(args.out)


if __name__ == "__main__":
    main()
