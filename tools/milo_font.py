#!/usr/bin/env python3
"""Decode RndFont (revision 15) segments in PS2 ``.milo_ps2`` files.

Layout (see docs/milo_font_format.md; in the GH2 binary these are
RndFont::Save ``FUN_001fa690`` and RndFont::Load ``FUN_001fa9c0``):

    u32  revision = 15
    9B   Object base (u32 0, empty string, u8 0)
    str  material_name          e.g. "helveticablack.mat" (ObjPtr<RndMat>)
    f32  this+0x1048  cell_width
    f32  this+0x104c  cell_height
    f32  this+0x1050  default_text_size (inferred; 0 = unset)
    f32  this+0x1044  base_kern (added to every kern pair)
    str  charset                bytes in atlas-layout order
    u8   has_kerning_table
    if has_kerning_table:
      u32 kern_count
      kern_count x (u32 pair_word, f32 kern_value)
        pair_word: byte0 = first char, byte1 = second char, bytes2-3 =
        sign extension of the low 16 bits (0x0000, or 0xffff if byte1 >= 0x80)
    str  fallback_name          e.g. "helveticablack.font" (ObjPtr<RndFont>)
    u8   this+0x1068  fixed_width (monospace)
    u8   this+0x1074  flag_1074 (see docs; 1 = editor-generated metrics)
    u32  stored_tex_width
    u32  stored_tex_height
    f32  this+0x106c  uv_scale_x  (= cell_width / canvas_width)
    f32  this+0x1070  uv_scale_y  (= cell_height / canvas_height)
    256 x (f32 u0, f32 v0, f32 width, f32 advance)   glyphs indexed by byte

Glyph UVs at draw time (FUN_001f9bd0):
    uv_min = (u0, v0);  uv_max = (u0 + width*uv_scale_x, v0 + uv_scale_y)
Advance of a character (FUN_001f9ec0, proportional fonts):
    advance + kern(prev, char) + base_kern, all times the label text size.
With fixed_width set, kern is 0 and advance is 1.0.

The atlas texture is reached Font -> Mat (material_name) -> Tex; the tool
resolves it through the Dir table of contents, and falls back to matching
the embedded Tex by the stored tex size when that chain cannot be walked.

Usage:
  milo_font.py FILE...                 summarise each Font segment
  milo_font.py --json OUT FILE...      write metrics JSON (docs schema)
  milo_font.py --atlas-dir DIR FILE... write atlas PNGs into DIR
  milo_font.py --proof-dir DIR FILE... render proof strings into DIR
  milo_font.py --blood OUT FILE...     write a Blood metadata snippet
"""
import argparse
import json
import math
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from milo_ps2_decomp import MiloError, decode_texture, decompress_outer, parse_root_dir, scan_textures

DEAD = b"\xad\xde\xad\xde"
FONT_REVISION = 15


class FontError(ValueError):
    pass


def _u32(buf, off):
    return struct.unpack_from("<I", buf, off)[0]


def _round(x, nd=9):
    v = round(float(x), nd)
    return 0.0 if v == 0 else v


def _round_px(x):
    return int(math.floor(float(x) + 0.5))


def _read_str(buf, off, what):
    if off + 4 > len(buf):
        raise FontError(f"{what}: truncated string length")
    n = _u32(buf, off)
    if n > 8192 or off + 4 + n > len(buf):
        raise FontError(f"{what}: implausible string length {n}")
    return bytes(buf[off + 4:off + 4 + n]), off + 4 + n


def _check_name(b, what):
    if not b or any(c < 32 or c > 126 for c in b):
        raise FontError(f"{what}: not a printable name: {b[:40]!r}")


def parse_font_segment(seg):
    """Parse one Font segment starting at its revision word.

    ``seg`` may run past the segment end into the rest of the stream;
    the returned dict carries ``consumed`` so the caller can verify the
    segment ends exactly at the next 0xDEADDEAD (or EOF).
    """
    if len(seg) < 13 or _u32(seg, 0) != FONT_REVISION:
        raise FontError("bad Font revision")
    warnings = []
    base = bytes(seg[4:13])
    off = 13
    mat_b, off = _read_str(seg, off, "material_name")
    _check_name(mat_b, "material_name")
    cell_w, cell_h, default_text_size, base_kern = struct.unpack_from("<ffff", seg, off)
    off += 16
    for label, v in (("cell_width", cell_w), ("cell_height", cell_h),
                     ("default_text_size", default_text_size), ("base_kern", base_kern)):
        if not math.isfinite(v):
            raise FontError(f"{label}: not finite")
    if cell_w <= 0 or cell_h <= 0:
        raise FontError("cell size must be positive")
    charset, off = _read_str(seg, off, "charset")
    if charset[:1] == b"\xa0":
        warnings.append("charset starts with byte 0xa0 (NBSP); editor converts it to space")
    if off >= len(seg):
        raise FontError("truncated kerning flag")
    has_kern = seg[off]
    off += 1
    if has_kern not in (0, 1):
        raise FontError(f"has_kerning_table: implausible byte {has_kern}")
    kern_raw = []
    pairword_bad = 0
    if has_kern:
        if off + 4 > len(seg):
            raise FontError("truncated kerning count")
        count = _u32(seg, off)
        off += 4
        if count > 262144 or off + count * 8 > len(seg):
            raise FontError(f"kerning count {count} overruns segment")
        kern_raw = []
        for _ in range(count):
            pair_word, value = struct.unpack_from("<If", seg, off)
            off += 8
            if not math.isfinite(value):
                raise FontError("kerning value not finite")
            c1 = pair_word & 0xFF
            c2 = (pair_word >> 8) & 0xFF
            expect_high = 0xFFFF if c2 >= 0x80 else 0x0000
            if (pair_word >> 16) != expect_high:
                pairword_bad += 1
            kern_raw.append((c1, c2, value))
        if pairword_bad:
            warnings.append(f"{pairword_bad} kern pair words lack the expected "
                            "sign-extension high bytes (low 16 bits still used)")
    fb_b, off = _read_str(seg, off, "fallback_name")
    _check_name(fb_b, "fallback_name")
    if off + 2 + 8 + 8 > len(seg):
        raise FontError("truncated flags/tex-size/scales")
    fixed_width = seg[off] != 0
    flag1074 = seg[off + 1] != 0
    off += 2
    stored_w, stored_h = struct.unpack_from("<II", seg, off)
    off += 8
    scale_x, scale_y = struct.unpack_from("<ff", seg, off)
    off += 8
    if not (0 < stored_w <= 8192 and 0 < stored_h <= 8192):
        raise FontError(f"stored tex size implausible: {stored_w}x{stored_h}")
    if not (math.isfinite(scale_x) and math.isfinite(scale_y)
            and scale_x > 0 and scale_y > 0):
        raise FontError("uv scales must be positive finite floats")
    if off + 256 * 16 > len(seg):
        raise FontError("truncated glyph table")
    glyphs = []
    for _ in range(256):
        g = struct.unpack_from("<ffff", seg, off)
        off += 16
        if not all(math.isfinite(v) for v in g):
            raise FontError("glyph metric not finite")
        glyphs.append(g)
    return {
        "base_bytes": base,
        "material_name": mat_b.decode("ascii"),
        "cell_width": cell_w,
        "cell_height": cell_h,
        "default_text_size": default_text_size,
        "base_kern": base_kern,
        "charset": bytes(charset),
        "has_kerning_table": bool(has_kern),
        "kern_raw": kern_raw,
        "fallback_name": fb_b.decode("ascii"),
        "fixed_width": bool(fixed_width),
        "flag_1074": bool(flag1074),
        "stored_tex_size": (stored_w, stored_h),
        "uv_scale": (scale_x, scale_y),
        "glyphs": glyphs,
        "consumed": off,
        "warnings": warnings,
    }


def _find_candidates(stream, root):
    """Yield (offset, parsed_dict) for each Font segment in the stream."""
    toc_names = set()
    toc_mats = set()
    toc_fonts = set()
    if root:
        toc_fonts = {n for t, n in root["toc"] if t == "Font"}
        toc_mats = {n for t, n in root["toc"] if t == "Mat"}
        toc_names = toc_fonts | toc_mats
    found = []
    for m in re.finditer(re.escape(DEAD + struct.pack("<I", FONT_REVISION)), stream):
        start = m.start() + 4
        try:
            d = parse_font_segment(stream[start:])
        except (FontError, struct.error):
            continue
        end = start + d["consumed"]
        if end != len(stream) and stream[end:end + 4] != DEAD:
            continue
        if toc_names and not (d["material_name"] in toc_mats
                              or d["fallback_name"] in toc_fonts):
            continue
        if found and start < found[-1][0] + found[-1][1]["consumed"]:
            continue  # inside a previously accepted segment
        found.append((start, d))
    return found


def _mat_segments(stream, root):
    """Map Mat object name -> Tex object name via rev-27 Mat segments.

    Mat segments are enumerated in stream order and matched to the TOC
    Mat entries in order.  A segment counts as a Mat when it contains a
    length-prefixed string equal to a TOC Tex name.
    """
    if not root:
        return {}
    toc_tex = [n for t, n in root["toc"] if t == "Tex"]
    toc_mat = [n for t, n in root["toc"] if t == "Mat"]
    if not toc_mat or not toc_tex:
        return {}
    tex_bytes = {name.encode("ascii"): name for name in toc_tex}
    segs = []
    for m in re.finditer(re.escape(DEAD + struct.pack("<I", 27)), stream):
        start = m.start() + 4
        end = stream.find(DEAD, start)
        if end < 0 or end - start > 65536:
            continue
        seg = stream[start:end]
        hits = [name for raw, name in tex_bytes.items()
                if struct.pack("<I", len(raw)) + raw in seg]
        if len(hits) == 1:
            segs.append(hits[0])
    if len(segs) != len(toc_mat):
        return {}
    return dict(zip(toc_mat, segs))


def resolve_atlas(stream, root, font):
    """Return (tex_record_or_None, tex_object_name, method)."""
    records = scan_textures(stream)
    toc_tex = [n for t, n in root["toc"] if t == "Tex"] if root else []
    by_object = {}
    if root and len(toc_tex) == len(records):
        by_object = dict(zip(toc_tex, records))
    mat_tex = _mat_segments(stream, root)
    tex_name = mat_tex.get(font["material_name"])
    if tex_name and tex_name in by_object and by_object[tex_name]["embedded"]:
        return by_object[tex_name], tex_name, "mat-segment->toc-tex"
    cands = [r for r in records if r["embedded"]
             and (r["width"], r["height"]) == font["stored_tex_size"]]
    if len(cands) == 1:
        return cands[0], _object_name(root, cands[0], records), "unique-tex-by-stored-size"
    if cands:
        stem = os.path.splitext(font["material_name"])[0].lower()
        by_stem = [r for r in cands if stem and stem in r["filename"].lower()]
        pick = by_stem[0] if len(by_stem) == 1 else cands[0]
        method = "tex-by-stored-size+filename" if len(by_stem) == 1 else \
            "tex-by-stored-size-first-match(ambiguous)"
        return pick, _object_name(root, pick, records), method
    return None, tex_name, "unresolved"


def _object_name(root, record, records):
    if not root:
        return None
    toc_tex = [n for t, n in root["toc"] if t == "Tex"]
    if len(toc_tex) == len(records) and record in records:
        return toc_tex[records.index(record)]
    return None


def _ink_bbox(rgba, width, height, rx, ry, rw, rh):
    x0 = max(rx, 0)
    y0 = max(ry, 0)
    x1 = min(rx + rw, width)
    y1 = min(ry + rh, height)
    if x1 <= x0 or y1 <= y0:
        return None
    lo_x, lo_y = x1, y1
    hi_x = hi_y = -1
    for yy in range(y0, y1):
        row = yy * width * 4 + 3
        for xx in range(x0, x1):
            if rgba[row + xx * 4]:
                if xx < lo_x:
                    lo_x = xx
                if xx > hi_x:
                    hi_x = xx
                if yy < lo_y:
                    lo_y = yy
                if yy > hi_y:
                    hi_y = yy
    if hi_x < 0:
        return None
    return [lo_x, lo_y, hi_x + 1, hi_y + 1]


def font_to_json(src_path, stream, root, font, seg_offset, font_name, atlas):
    rec, tex_object_name, method = atlas
    warnings = list(font["warnings"])
    sw, sh = font["stored_tex_size"]
    scale_x, scale_y = font["uv_scale"]
    if rec is not None:
        aw, ah = rec["width"], rec["height"]
    else:
        aw, ah = sw, sh
        warnings.append("no embedded atlas texture resolved")
    canvas = (font["cell_width"] / scale_x, font["cell_height"] / scale_y)
    canvas_is_stored = abs(canvas[0] - sw) < 0.5 and abs(canvas[1] - sh) < 0.5
    if not canvas_is_stored:
        warnings.append(
            f"uv_scale implies a {canvas[0]:g}x{canvas[1]:g} canvas, not the "
            f"stored {sw}x{sh}; the file atlas is a scaled copy (rects here "
            "use the file atlas size with the stored scales)")
    if rec is not None and (aw, ah) != (sw, sh):
        warnings.append(f"atlas is {aw}x{ah} but Font stored tex size is {sw}x{sh}")
    eff_cell_w = scale_x * aw
    eff_cell_h = scale_y * ah

    rgba = None
    if rec is not None and rec["embedded"]:
        try:
            _w, _h, rgba = decode_texture(stream, rec, 0)
        except MiloError as exc:
            warnings.append(f"atlas decode failed: {exc}")
            rgba = None

    charset_set = set(font["charset"])
    glyphs_out = []
    oob = 0
    for code, (u0, v0, w_norm, a_norm) in enumerate(font["glyphs"]):
        if u0 == v0 == w_norm == a_norm == 0.0:
            continue
        if u0 < -1e-6 or v0 < -1e-6 or u0 + w_norm * scale_x > 1.0 + 1e-4 \
                or v0 + scale_y > 1.0 + 1e-4:
            oob += 1
        rx_f = u0 * aw
        ry_f = v0 * ah
        rw_f = w_norm * scale_x * aw
        rh_f = scale_y * ah
        rx, ry = _round_px(rx_f), _round_px(ry_f)
        rw, rh = _round_px(rw_f), _round_px(rh_f)
        ink = _ink_bbox(rgba, aw, ah, rx, ry, rw, rh) if rgba is not None else None
        glyphs_out.append({
            "code": code,
            "char": chr(code),
            "in_charset": code in charset_set,
            "u0": _round(u0),
            "v0": _round(v0),
            "width": _round(w_norm),
            "advance": _round(a_norm),
            "rect_px": [_round(rx_f, 4), _round(ry_f, 4),
                        _round(rw_f, 4), _round(rh_f, 4)],
            "rect_px_rounded": [rx, ry, rw, rh],
            "advance_px": _round(a_norm * eff_cell_w, 4),
            "ink_bbox_px": ink,
        })
    if oob:
        warnings.append(f"{oob} glyph rect(s) fall outside the atlas UV square")

    kern_eff = {}
    kern_all = {}
    for c1, c2, value in font["kern_raw"]:
        kern_all.setdefault((c1, c2), []).append(value)
        kern_eff[(c1, c2)] = value  # last occurrence wins (engine hash order)
    kern_duplicates = [
        {"pair": [c1, c2], "values": [_round(v) for v in vals]}
        for (c1, c2), vals in sorted(kern_all.items()) if len(vals) > 1
    ]

    return {
        "name": font_name,
        "source_file": os.path.basename(src_path),
        "segment_offset": seg_offset,
        "segment_length": font["consumed"],
        "revision": FONT_REVISION,
        "object_base_hex": font["base_bytes"].hex(),
        "material_name": font["material_name"],
        "fallback_name": font["fallback_name"],
        "fallback_is_self": font["fallback_name"] == font_name,
        "cell_width": _round(font["cell_width"]),
        "cell_height": _round(font["cell_height"]),
        "default_text_size": _round(font["default_text_size"]),
        "base_kern": _round(font["base_kern"]),
        "fixed_width": font["fixed_width"],
        "flag_1074": font["flag_1074"],
        "charset_codes": list(font["charset"]),
        "charset": font["charset"].decode("latin1"),
        "has_kerning_table": font["has_kerning_table"],
        "kerning": {chr(c1) + chr(c2): _round(v)
                    for (c1, c2), v in sorted(kern_eff.items())},
        "kerning_duplicate_pairs": kern_duplicates,
        "stored_tex_size": [sw, sh],
        "uv_scale": [_round(scale_x), _round(scale_y)],
        "uv_canvas_px": [_round(canvas[0], 4), _round(canvas[1], 4)],
        "effective_cell_px": [_round(eff_cell_w, 4), _round(eff_cell_h, 4)],
        "line_height_ratio": _round(font["cell_height"] / font["cell_width"]),
        "atlas": {
            "tex_object_name": tex_object_name,
            "bitmap_source": rec["filename"] if rec else None,
            "width": aw if rec else None,
            "height": ah if rec else None,
            "bits_per_pixel": rec["bits"] if rec else None,
            "embedded": bool(rec and rec["embedded"]),
            "resolution": method,
        },
        "glyphs": glyphs_out,
        "counts": {
            "charset_length": len(font["charset"]),
            "glyphs_nonzero": len(glyphs_out),
            "kerning_pairs_raw": len(font["kern_raw"]),
            "kerning_pairs_effective": len(kern_eff),
            "kerning_duplicate_pairs": len(kern_duplicates),
        },
        "warnings": warnings,
        "_atlas_record": rec,
        "_rgba": rgba,
    }


def load_fonts(path):
    """Return (root_dir, [font_json_dict, ...]) for one .milo_ps2 file."""
    data = open(path, "rb").read()
    stream, _info = decompress_outer(data)
    try:
        root = parse_root_dir(stream)
    except Exception:
        root = None
    found = _find_candidates(stream, root)
    toc_fonts = [n for t, n in root["toc"] if t == "Font"] if root else []
    fonts = []
    for i, (offset, font) in enumerate(found):
        if len(toc_fonts) == len(found):
            name = toc_fonts[i]
        elif font["fallback_name"] in toc_fonts:
            name = font["fallback_name"]
        else:
            name = os.path.splitext(font["material_name"])[0] + ".font"
        atlas = resolve_atlas(stream, root, font)
        fonts.append(font_to_json(path, stream, root, font, offset, name, atlas))
    return root, fonts


def public(font):
    """Strip private decode internals (atlas bytes/record) from a font dict."""
    return {k: v for k, v in font.items() if not k.startswith("_")}


GLYPH_FIELDS = ["code", "u0", "v0", "width", "advance",
                "rect_x_px", "rect_y_px", "rect_w_px", "rect_h_px",
                "ink_bbox_px"]


def _glyph_tuple(g):
    return [g["code"], g["u0"], g["v0"], g["width"], g["advance"],
            g["rect_px"][0], g["rect_px"][1], g["rect_px"][2], g["rect_px"][3],
            g["ink_bbox_px"]]


def write_json(path, fonts):
    out_fonts = []
    for f in fonts:
        pf = public(f)
        pf["glyphs"] = [_glyph_tuple(g) for g in f["glyphs"]]
        out_fonts.append(pf)
    payload = {"format": "milo_font_metrics/1",
               "tool": "tools/milo_font.py",
               "schema": {
                   "glyph_fields": GLYPH_FIELDS,
                   "notes": ("rect_*_px are native atlas pixels: "
                             "x=u0*atlas_w, y=v0*atlas_h, "
                             "w=width*uv_scale_x*atlas_w, h=uv_scale_y*atlas_h. "
                             "Advance in native pixels is "
                             "advance*effective_cell_px[0]. "
                             "ink_bbox_px is [x0,y0,x1,y1) of alpha>0 pixels "
                             "inside the rounded rect, or null. "
                             "Kerning keys are two latin1 characters "
                             "(previous, current); values are in font units, "
                             "before the per-font base_kern is added.")},
               "fonts": out_fonts}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1, ensure_ascii=True)
        fh.write("\n")


def _font_stem(font):
    name = font["name"]
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.splitext(name)[0])


def write_atlas_png(font, outdir):
    from PIL import Image
    if font["_rgba"] is None:
        return None
    os.makedirs(outdir, exist_ok=True)
    stem = _unique_stem(outdir, _font_stem(font) + "_atlas")
    path = os.path.join(outdir, stem + ".png")
    img = Image.frombytes("RGBA", (font["atlas"]["width"], font["atlas"]["height"]),
                          font["_rgba"])
    img.save(path)
    return path


def _unique_stem(outdir, stem):
    base = stem
    n = 2
    while os.path.exists(os.path.join(outdir, stem + ".png")):
        stem = f"{base}_{n}"
        n += 1
    return stem


def _kern_at(font, prev, cur):
    if prev is None or prev == 0 or cur == 0 or font["fixed_width"]:
        return 0.0
    if not font["has_kerning_table"]:
        pair = 0.0
    else:
        pair = font["kerning"].get(chr(prev) + chr(cur), 0.0)
    return pair + font["base_kern"]


def render_proof(font, lines, outdir, scale=3):
    """Render proof lines with engine layout (Pillow), save and return path."""
    from PIL import Image
    if font["_rgba"] is None:
        return None
    aw, ah = font["atlas"]["width"], font["atlas"]["height"]
    atlas = Image.frombytes("RGBA", (aw, ah), font["_rgba"])
    ss = 4
    big = atlas.resize((aw * ss, ah * ss), Image.NEAREST)
    by_code = {g["code"]: g for g in font["glyphs"]}
    eff_w, eff_h = font["effective_cell_px"]

    def filtered(line):
        keep = []
        for ch in line:
            code = ord(ch)
            if code < 256 and code in by_code:
                keep.append(ch)
        return "".join(keep)

    use_lines = [filtered(line) for line in lines]
    use_lines = [line for line in use_lines if line.strip()]
    if not use_lines:
        fb = "".join(chr(c) for c in font["charset_codes"] if 32 <= c < 127)
        use_lines = [fb] if fb else ["".join(chr(c) for c in font["charset_codes"])]
    laid = []
    max_w = 0.0
    for line in use_lines:
        pen = 0.0
        quads = []
        prev = None
        for ch in line:
            code = ord(ch)
            g = by_code[code]
            pen += _kern_at(font, prev, code) * eff_w
            qw = g["width"] * eff_w
            adv = eff_w if font["fixed_width"] else g["advance"] * eff_w
            if g["width"] > 0 and code != 9:  # tab is whitespace: advance only
                quads.append((pen, qw, g))
            pen += adv
            prev = code
        laid.append((quads, pen))
        max_w = max(max_w, pen)
    pad = 12
    quad_h = eff_h
    canvas_w = int(math.ceil(max_w * scale)) + 2 * pad
    canvas_h = int(math.ceil(len(laid) * (quad_h + 4) * scale)) + 2 * pad

    def checker(size):
        img = Image.new("RGBA", size, (150, 150, 150, 255))
        px = img.load()
        step = 24
        for yy in range(size[1]):
            for xx in range(size[0]):
                if (xx // step + yy // step) % 2:
                    px[xx, yy] = (92, 92, 92, 255)
        return img

    canvas = checker((canvas_w, canvas_h))
    for li, (quads, _pen) in enumerate(laid):
        baseline = pad + li * int((quad_h + 4) * scale) + int(quad_h * scale)
        for x0, qw, g in quads:
            rx, ry, rw, rh = g["rect_px"]
            box = (int(round(rx * ss)), int(round(ry * ss)),
                   int(round((rx + rw) * ss)), int(round((ry + rh) * ss)))
            box = (max(box[0], 0), max(box[1], 0),
                   min(box[2], aw * ss), min(box[3], ah * ss))
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            crop = big.crop(box)
            dw = max(1, int(round(qw * scale)))
            dh = max(1, int(round(quad_h * scale)))
            crop = crop.resize((dw, dh), Image.BILINEAR)
            canvas.alpha_composite(crop, (pad + int(round(x0 * scale)),
                                          baseline - dh))
    os.makedirs(outdir, exist_ok=True)
    stem = _unique_stem(outdir, _font_stem(font) + "_proof")
    path = os.path.join(outdir, stem + ".png")
    canvas.convert("RGB").save(path)
    return path


DEFAULT_PROOF_LINES = ["GUITAR HERO II 0123456789",
                       "AVATAR Wavy 0123456789",
                       "The Quick Brown Fox 0123456789"]


def blood_snippet(fonts):
    """Blood-flavoured integer tables at native atlas size (illustrative)."""
    out = ["// Generated by tools/milo_font.py --blood; illustrative schema,",
           "// not wired into port/src. Values are native atlas pixels",
           "// (advances/rects rounded to integers; kerning is milli-units)."]
    for font in fonts:
        stem = re.sub(r"[^A-Za-z0-9_]+", "_", _font_stem(font))
        ns = f"milo_font_{stem}"
        glyphs = sorted(font["glyphs"], key=lambda g: g["code"])
        codes = [g["code"] for g in glyphs]
        eff_w, eff_h = font["effective_cell_px"]

        def arr(name, values):
            lines = [f"pub const {name}: [i32; {len(values)}] = ["]
            for i in range(0, len(values), 16):
                lines.append("    " + ", ".join(str(v) for v in values[i:i + 16]) + ",")
            lines.append("]")
            return lines

        out.append("")
        out.append(f"namespace {ns}")
        out.append(f"pub const CELL_W_PX: i32 = {_round_px(eff_w)}")
        out.append(f"pub const CELL_H_PX: i32 = {_round_px(eff_h)}")
        out.append(f"pub const ATLAS_W: i32 = {font['atlas']['width'] or 0}")
        out.append(f"pub const ATLAS_H: i32 = {font['atlas']['height'] or 0}")
        out.append(f"pub const FIXED_WIDTH: bool = "
                   f"{'true' if font['fixed_width'] else 'false'}")
        out += arr("CODES", codes)
        out += arr("RECT_X", [_round_px(g["rect_px"][0]) for g in glyphs])
        out += arr("RECT_Y", [_round_px(g["rect_px"][1]) for g in glyphs])
        out += arr("RECT_W", [_round_px(g["rect_px"][2]) for g in glyphs])
        out += arr("RECT_H", [_round_px(g["rect_px"][3]) for g in glyphs])
        out += arr("ADV_PX", [_round_px(g["advance_px"]) for g in glyphs])
        pairs = sorted(font["kerning"].items())
        out += arr("KERN_A", [ord(k[0]) for k, _v in pairs] or [0])
        out += arr("KERN_B", [ord(k[1]) for k, _v in pairs] or [0])
        out += arr("KERN_MILLI", [int(round(v * 1000)) for _k, v in pairs] or [0])
        out.append(f"pub const KERN_COUNT: u64 = {len(pairs)}u64")
    return "\n".join(out) + "\n"


def summarise(path, fonts):
    print(f"== {path}")
    if not fonts:
        print("   (no RndFont revision-15 segment found)")
        return
    for f in fonts:
        a = f["atlas"]
        cs = f["charset_codes"]
        cs_txt = "".join(chr(c) if 32 <= c < 127 else "." for c in cs[:48])
        print(f"   Font {f['name']} @{f['segment_offset']} len={f['segment_length']} "
              f"mat={f['material_name']} fallback={f['fallback_name']}")
        print(f"     cell={f['cell_width']:g}x{f['cell_height']:g} "
              f"default_text_size={f['default_text_size']:g} base_kern={f['base_kern']:g} "
              f"fixed_width={f['fixed_width']} flag1074={f['flag_1074']}")
        print(f"     charset[{len(cs)}]={cs_txt!r}{'...' if len(cs) > 48 else ''}")
        print(f"     kerning table={f['has_kerning_table']} "
              f"pairs(raw/effective/dup)={f['counts']['kerning_pairs_raw']}/"
              f"{f['counts']['kerning_pairs_effective']}/{f['counts']['kerning_duplicate_pairs']} "
              f"glyphs_nonzero={f['counts']['glyphs_nonzero']}")
        print(f"     stored_tex={f['stored_tex_size']} uv_scale={f['uv_scale']} "
              f"effective_cell_px={f['effective_cell_px']}")
        print(f"     atlas {a['width']}x{a['height']} {a['bits_per_pixel']}bpp "
              f"embedded={a['embedded']} tex={a['tex_object_name']} "
              f"src={a['bitmap_source']} via {a['resolution']}")
        for w in f["warnings"]:
            print(f"     warning: {w}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+", help=".milo_ps2 file(s)")
    ap.add_argument("--json", metavar="OUT", help="write metrics JSON to OUT")
    ap.add_argument("--atlas-dir", metavar="DIR", help="write atlas PNGs into DIR")
    ap.add_argument("--proof-dir", metavar="DIR",
                    help="render proof-string PNGs into DIR")
    ap.add_argument("--proof-text", metavar="TEXT", action="append",
                    help="proof line (repeatable; replaces the defaults)")
    ap.add_argument("--blood", metavar="OUT",
                    help="write a Blood metadata snippet to OUT (not port/src)")
    args = ap.parse_args(argv)

    status = 0
    all_fonts = []
    for path in args.files:
        try:
            root, fonts = load_fonts(path)
        except (OSError, MiloError, FontError, struct.error) as exc:
            print(f"{path}: error: {exc}", file=sys.stderr)
            status = 1
            continue
        toc_font_count = sum(1 for t, _n in root["toc"] if t == "Font") if root else 0
        if not fonts and toc_font_count:
            print(f"{path}: error: TOC declares {toc_font_count} Font(s) but none parsed",
                  file=sys.stderr)
            status = 1
        elif not fonts:
            print(f"== {path}\n   (no Font segment)")
            continue
        all_fonts.extend(fonts)
        if not (args.json or args.atlas_dir or args.proof_dir or args.blood):
            summarise(path, fonts)
            continue
        summarise(path, fonts)
        if args.atlas_dir:
            for f in fonts:
                out = write_atlas_png(f, args.atlas_dir)
                print(f"   atlas -> {out}")
                if out is None:
                    status = 1
        if args.proof_dir:
            for f in fonts:
                out = render_proof(f, args.proof_text or DEFAULT_PROOF_LINES,
                                   args.proof_dir)
                print(f"   proof -> {out}")
                if out is None:
                    status = 1
    if args.json and all_fonts:
        write_json(args.json, all_fonts)
        print(f"wrote {len(all_fonts)} font(s) to {args.json}")
    if args.blood and all_fonts:
        with open(args.blood, "w", encoding="utf-8") as fh:
            fh.write(blood_snippet(all_fonts))
        print(f"wrote Blood snippet for {len(all_fonts)} font(s) to {args.blood}")
    if (args.json or args.blood) and not all_fonts:
        status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
