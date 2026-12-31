#!/usr/bin/env python3
"""Pack original GH2 RndFont atlases/metrics into a trailing ui.bin section.

Reads the standalone fonts in expanded/ui/gen/<face>.milo_ps2 with the
canonical decoder in tools/milo_font.py (see docs/milo_font_format.md)
and appends a new `font_art` section AFTER milo_art in port/assets/ui.bin
(and port/web/data/ui.bin). All existing prefix bytes/sections (header,
proxy font atlas, logos, status/posters, visuals, milo_art) keep their
exact bytes and offsets; this tool truncates any previous font_art
section and re-appends it, so it is idempotent. Run it after
build_milo_art.py (build_visual_assets.py does: build_ui_assets ->
build_milo_art -> build_font_art). If ui.bin does not yet hold the
prefix+milo_art bytes, build_milo_art.main() is run first to rebuild
them (which in turn rebuilds the ui.bin prefix if needed).

Faces packed (index order is part of the format; keep stable):
   0 helveticablack             primary UI body/headers
   1 helveticablackcondensed    condensed headers/buttons (baked halo, RGBA)
   2 helveticathin              light body/labels
   3 impactor                   tall condensed display (titles/headers)
   4 impactor2                  wide variant of impactor (uppercase glyphs)
   5 blockletters               outlined block capitals
   6 blockletters_fill          filled block capitals (black outline, RGBA)
   7 receipt                    monospace stats (fixed width)
   8 rokk                       blackletter capitals/digits 0-2 (HUD flavour)
   9 gunsho                     dripping capitals (title flavour)
  10 clarendon                  slab serif body/headers
  11 serif                      serif body
  12 rockletters                rock-style capitals/digits

Section layout: one tightly shelf-packed glyph atlas per face, in face
order, concatenated. Glyphs are cropped to their ink bounding boxes
(from the font metrics) and packed into a 512-wide atlas. Most faces
are pure white alpha masks, stored as 1 byte/pixel (alpha only); the
two 8bpp faces with baked dark halo/outline art
(helveticablackcondensed, blockletters_fill) store RGBA (4 bytes/pixel)
and are composited as-is (label colour multiplies).

Generated metadata port/src/font_art_meta.blood (committed) holds, per
face: ids, effective cell size (native atlas px), base_kern (milli font
units), fixed-width / has-RGB flags, atlas offset/dims within the
section, glyph and kern table ranges; plus flat glyph tables (code,
atlas x/y/w/h of the ink crop, dx/up offsets in milli font units
 relative to the pen/baseline, advance in milli font units) and flat
kerning tables (packed pair prev*256+cur, value in milli font units,
before base_kern). Game.font_art in port/src/state.blood must be
exactly FONT_ART_BYTES long; this tool refuses to write metadata that
disagrees with it (same pattern as build_milo_art.py).

Metrics conventions (docs/milo_font_format.md §2/§4): one font unit is
one native effective-cell width in px; the engine text size S makes
pen advance = (advance + kern(prev,cur) + base_kern) * S, glyph quad
width = glyph.width * S, quad height = S * cell_h / cell_w. Here dx/up
are stored in milli font units so that at text size S (px):
    dest ink x  = pen + dx_milli * S / 1000
    dest ink bottom = baseline - up_milli * S / 1000
    dest ink w/h = native ink px * S / effective_cell_w
The per-face typographic baseline is the ink bottom of 'A' relative
to its glyph cell (caps sit on it; descenders go below), stored per
glyph as up_milli relative to that baseline.
"""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import milo_font
import build_milo_art
import build_ui_assets as bui

ROOT = bui.ROOT
PORT = bui.PORT
ATLAS_W = 512

# Face order in the section (stable; gh.font_art FACE_* constants mirror it).
FACES = [
    'helveticablack',
    'helveticablackcondensed',
    'helveticathin',
    'impactor',
    'impactor2',
    'blockletters',
    'blockletters_fill',
    'receipt',
    'rokk',
    'gunsho',
    'clarendon',
    'serif',
    'rockletters',
    # Appended after the original 13 (indices 13..18, stable): the
    # faces the original UI scenes' Text/BandLabel/BandButton records
    # actually reference (main buttons `impact`, difficulty buttons
    # `cutout`, career labels `tapeworm`, setlist rows `dyingmarker`,
    # venue buttons `hand`, endgame star ratings `stars`).
    'cutout',
    'tapeworm',
    'dyingmarker',
    'impact',
    'hand',
    'stars',
]
# Faces whose atlas carries baked RGB art (dark halo/outline) rather
# than a pure white mask; stored RGBA and composited as-is.
RGB_FACES = {'helveticablackcondensed', 'blockletters_fill', 'cutout'}


def _round_milli(x):
    return int(round(float(x) * 1000.0))


def _parse_const(path, name):
    m = re.search(rf'pub const {name}: u\w+ = (\d+)', open(path).read())
    if not m:
        raise RuntimeError(f'missing {name} in {path}')
    return int(m.group(1))


def collect_face(expanded, stem):
    """Decode one face; returns a dict with atlas bytes + metric rows."""
    path = os.path.join(expanded, 'ui', 'gen', stem + '.milo_ps2')
    if not os.path.isfile(path):
        raise RuntimeError(f'font source missing: {path}')
    _root, fonts = milo_font.load_fonts(path)
    if len(fonts) != 1:
        raise RuntimeError(f'{path}: expected 1 font, found {len(fonts)}')
    font = fonts[0]
    rgba = font['_rgba']
    if rgba is None:
        raise RuntimeError(f'{path}: no embedded atlas texture resolved')
    atlas_w = font['atlas']['width']
    atlas_h = font['atlas']['height']
    eff_w, eff_h = font['effective_cell_px']
    has_rgb = stem in RGB_FACES
    bpp = 4 if has_rgb else 1

    by_code = {g['code']: g for g in font['glyphs']}
    # Typographic baseline: ink bottom of 'A' relative to its own glyph
    # rect (fallback X/H, then the cell bottom). Glyph rects sit in
    # different atlas rows, so the baseline must be cell-relative, not
    # an absolute atlas Y.
    baseline_in_cell = None
    for cand in (65, 88, 72):
        g = by_code.get(cand)
        if g is not None and g['ink_bbox_px'] is not None:
            baseline_in_cell = float(g['ink_bbox_px'][3]) - float(g['rect_px'][1])
            break
    if baseline_in_cell is None:
        baseline_in_cell = float(eff_h)

    # Shelf-pack ink crops in code order into an ATLAS_W-wide atlas.
    placements = {}  # code -> (ax, ay, w, h)
    x = y = row_h = 0
    for g in font['glyphs']:
        ib = g['ink_bbox_px']
        if ib is None or g['code'] == 9:
            continue  # tab is advance-only whitespace (see doc §2.2)
        w = ib[2] - ib[0]
        h = ib[3] - ib[1]
        if w <= 0 or h <= 0:
            continue
        if x + w > ATLAS_W:
            x = 0
            y += row_h
            row_h = 0
        placements[g['code']] = (x, y, w, h)
        x += w
        if h > row_h:
            row_h = h
    packed_h = y + row_h
    atlas = bytearray(ATLAS_W * packed_h * bpp)
    glyph_rows = []
    for g in font['glyphs']:
        code = g['code']
        adv_milli = _round_milli(g['advance'])
        ib = g['ink_bbox_px']
        if ib is not None and code != 9 and code in placements:
            ax, ay, w, h = placements[code]
            x0, y0, x1, y1 = ib
            for row in range(h):
                srow = ((y0 + row) * atlas_w + x0) * 4
                drow = ((ay + row) * ATLAS_W + ax) * bpp
                if has_rgb:
                    atlas[drow:drow + w * 4] = rgba[srow:srow + w * 4]
                else:
                    src = rgba[srow:srow + w * 4]
                    # White-mask faces: RGB must be 255 wherever ink is;
                    # assert so an RGB face is never silently flattened.
                    for i in range(w):
                        r, gg, b, a = src[i * 4:i * 4 + 4]
                        if a > 0 and (r != 255 or gg != 255 or b != 255):
                            raise RuntimeError(
                                f'{stem} code {code}: non-white ink in an '
                                'alpha-only face; add it to RGB_FACES')
                        atlas[drow + i] = a
            dx_milli = _round_milli((x0 - g['rect_px'][0]) / eff_w)
            up_milli = _round_milli(
                (float(g['rect_px'][1]) + baseline_in_cell - y1) / eff_w)
            glyph_rows.append((code, ax, ay, w, h, dx_milli, up_milli,
                               adv_milli))
        elif adv_milli > 0:
            # Blank glyph (space, tab, ...): advance only, no ink.
            glyph_rows.append((code, 0, 0, 0, 0, 0, 0, adv_milli))
    glyph_rows.sort(key=lambda r: r[0])

    kern_rows = []
    for pair, value in font['kerning'].items():
        milli = _round_milli(value)
        if milli == 0:
            continue  # runtime adds base_kern anyway; zero pair is a no-op
        packed = ord(pair[0]) * 256 + ord(pair[1])
        kern_rows.append((packed, milli))
    kern_rows.sort()

    return {
        'id': stem,
        'cell_w': int(round(eff_w)),
        'cell_h': int(round(eff_h)),
        'base_kern_milli': _round_milli(font['base_kern']),
        'fixed': 1 if font['fixed_width'] else 0,
        'has_rgb': 1 if has_rgb else 0,
        'bpp': bpp,
        'atlas_w': ATLAS_W,
        'atlas_h': packed_h,
        'atlas': bytes(atlas),
        'glyphs': glyph_rows,
        'kern': kern_rows,
    }


def collect(expanded):
    return [collect_face(expanded, stem) for stem in FACES]


def prefix_and_milo_len():
    """(prefix_len, milo_len): byte ranges before the font_art section."""
    prefix_len = build_milo_art.prefix_layout()
    milo_meta = os.path.join(PORT, 'src/milo_art_meta.blood')
    milo_len = _parse_const(milo_meta, 'MILO_ART_BYTES')
    milo_off = _parse_const(milo_meta, 'MILO_ART_FILE_OFFSET')
    if milo_off != prefix_len:
        raise RuntimeError(f'milo_art starts at {milo_off} but the ui.bin '
                           f'prefix is {prefix_len} bytes; regenerate '
                           'milo_art_meta.blood with build_milo_art.py')
    return prefix_len, milo_len


def ensure_prefix_and_milo():
    """Return (prefix+milo bytes, prefix_len) for ui.bin.

    Reuses the existing ui.bin when it already holds the full prefix +
    milo_art section (the common case); otherwise rebuilds via
    build_milo_art.main() (which rebuilds the prefix itself if needed).
    Any previous font_art section is truncated away.
    """
    ui_path = os.path.join(PORT, 'assets/ui.bin')
    prefix_len, milo_len = prefix_and_milo_len()
    need = prefix_len + milo_len
    if not (os.path.isfile(ui_path) and os.path.getsize(ui_path) >= need):
        build_milo_art.main()
        prefix_len, milo_len = prefix_and_milo_len()
        need = prefix_len + milo_len
    with open(ui_path, 'rb') as fh:
        data = fh.read(need)
    if len(data) != need:
        raise RuntimeError(f'{ui_path} shorter than expected prefix+milo '
                           f'{need} bytes')
    if data[:4] != b'GHUI':
        raise RuntimeError(f'{ui_path} does not start with GHUI header')
    return data, prefix_len


def _fmt_array(lines, name, typ, vals):
    lines.append(f'pub const {name}: [{typ}; {len(vals)}] = [')
    for i in range(0, len(vals), 16):
        lines.append('    ' + ', '.join(str(v) for v in vals[i:i + 16]) + ',')
    lines.append(']')


def write_meta(faces, file_offset):
    offsets, total = [], 0
    glyph_start, glyph_count = [], []
    kern_start, kern_count = [], []
    glyph_flat = []  # (code, ax, ay, w, h, dx, up, adv)
    kern_flat = []
    for face in faces:
        offsets.append(total)
        total += len(face['atlas'])
        glyph_start.append(len(glyph_flat))
        glyph_count.append(len(face['glyphs']))
        glyph_flat.extend(face['glyphs'])
        kern_start.append(len(kern_flat))
        kern_count.append(len(face['kern']))
        kern_flat.extend(face['kern'])

    lines = ['namespace font_art_meta', '']
    lines.append('// Generated by tools/build_font_art.py from the original')
    lines.append('// GH2 RndFont atlases/metrics (tools/milo_font.py; see')
    lines.append('// docs/milo_font_format.md). Do not edit by hand.')
    lines.append('// Section layout: one tightly packed glyph atlas per')
    lines.append('// face in FACE_IDS order. Alpha faces store 1 byte/px')
    lines.append('// (glyph alpha); RGB faces (FACE_HAS_RGB) store RGBA')
    lines.append('// 4 bytes/px composited as-is. Glyph ink crops are')
    lines.append('// packed left-to-right, top-to-bottom in code order')
    lines.append('// into FACE_ATLAS_W-wide atlases.')
    lines.append('// Per-glyph dx/up/advance and per-face base_kern are')
    lines.append('// milli font units (1 unit = 1 native effective cell')
    lines.append('// width). At text size S px: advance = (adv_milli +')
    lines.append('// kern_milli(prev,cur) + base_kern_milli) * S / 1000')
    lines.append('// (fixed-width faces: advance = S, kern skipped),')
    lines.append('// ink x = pen + dx_milli*S/1000, ink bottom =')
    lines.append('// baseline - up_milli*S/1000, ink w/h = native px *')
    lines.append('// S / FACE_CELL_W. KERN_PAIR packs prev*256+cur.')
    lines.append('')
    lines.append(f'pub const FONT_ART_BYTES: u64 = {total}u64')
    lines.append(f'pub const FONT_ART_FILE_OFFSET: u64 = {file_offset}u64')
    lines.append(f'pub const ATLAS_W: u64 = {ATLAS_W}u64')
    lines.append(f'pub const FACE_COUNT: u64 = {len(faces)}u64')
    lines.append(f'pub const GLYPH_COUNT: u64 = {len(glyph_flat)}u64')
    lines.append(f'pub const KERN_COUNT: u64 = {len(kern_flat)}u64')
    lines.append(f'pub const FACE_IDS: [str; {len(faces)}] = [')
    for face in faces:
        lines.append(f'    "{face["id"]}"')
    lines.append(']')
    _fmt_array(lines, 'FACE_CELL_W', 'i32', [f['cell_w'] for f in faces])
    _fmt_array(lines, 'FACE_CELL_H', 'i32', [f['cell_h'] for f in faces])
    _fmt_array(lines, 'FACE_BASE_KERN_MILLI', 'i32',
               [f['base_kern_milli'] for f in faces])
    _fmt_array(lines, 'FACE_FIXED', 'u32', [f['fixed'] for f in faces])
    _fmt_array(lines, 'FACE_HAS_RGB', 'u32', [f['has_rgb'] for f in faces])
    _fmt_array(lines, 'FACE_ATLAS_OFFSET', 'u64', offsets)
    _fmt_array(lines, 'FACE_ATLAS_W', 'u32', [f['atlas_w'] for f in faces])
    _fmt_array(lines, 'FACE_ATLAS_H', 'u32', [f['atlas_h'] for f in faces])
    _fmt_array(lines, 'FACE_GLYPH_START', 'u32', glyph_start)
    _fmt_array(lines, 'FACE_GLYPH_COUNT', 'u32', glyph_count)
    _fmt_array(lines, 'FACE_KERN_START', 'u32', kern_start)
    _fmt_array(lines, 'FACE_KERN_COUNT', 'u32', kern_count)
    _fmt_array(lines, 'GLYPH_CODE', 'u32', [g[0] for g in glyph_flat])
    _fmt_array(lines, 'GLYPH_AX', 'u32', [g[1] for g in glyph_flat])
    _fmt_array(lines, 'GLYPH_AY', 'u32', [g[2] for g in glyph_flat])
    _fmt_array(lines, 'GLYPH_W', 'u32', [g[3] for g in glyph_flat])
    _fmt_array(lines, 'GLYPH_H', 'u32', [g[4] for g in glyph_flat])
    _fmt_array(lines, 'GLYPH_DX_MILLI', 'i32', [g[5] for g in glyph_flat])
    _fmt_array(lines, 'GLYPH_UP_MILLI', 'i32', [g[6] for g in glyph_flat])
    _fmt_array(lines, 'GLYPH_ADV_MILLI', 'i32', [g[7] for g in glyph_flat])
    _fmt_array(lines, 'KERN_PAIR', 'u32', [k[0] for k in kern_flat])
    _fmt_array(lines, 'KERN_MILLI', 'i32', [k[1] for k in kern_flat])
    path = os.path.join(PORT, 'src/font_art_meta.blood')
    with open(path, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    return total


def _check_state_size(total):
    src_path = os.path.join(PORT, 'src/state.blood')
    m = re.search(r'font_art: \[u8; (\d+)\]', open(src_path).read())
    if not m:
        raise RuntimeError('Game.font_art not found in port/src/state.blood; '
                           'append pub font_art: [u8; N] there first')
    if int(m.group(1)) != total:
        raise RuntimeError(
            f'Game.font_art holds {m.group(1)} bytes but the packed '
            f'font_art section is {total}; update state.blood to match')


def main():
    expanded = bui.find_expanded()
    faces = collect(expanded)
    section = b''.join(f['atlas'] for f in faces)
    prefix_len, milo_len = prefix_and_milo_len()
    file_offset = prefix_len + milo_len
    _check_state_size(len(section))
    prefix, _plen = ensure_prefix_and_milo()
    total = write_meta(faces, file_offset)
    assert total == len(section)
    assert len(prefix) == file_offset
    out = prefix + section
    for rel in ('assets/ui.bin', 'web/data/ui.bin'):
        dest = os.path.join(PORT, *rel.split('/'))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, 'wb') as fh:
            fh.write(out)
    glyphs = sum(len(f['glyphs']) for f in faces)
    kerns = sum(len(f['kern']) for f in faces)
    print('font_art', len(section), 'bytes,', len(faces), 'faces,',
          glyphs, 'glyphs,', kerns, 'kern pairs | ui.bin', len(out),
          'prefix+milo', file_offset, 'font at', file_offset,
          '| expanded', expanded)
    for f in faces:
        print(f"  {f['id']:28} atlas {f['atlas_w']}x{f['atlas_h']} "
              f"x{f['bpp']}B = {len(f['atlas'])} bytes, "
              f"glyphs {len(f['glyphs'])}, kern {len(f['kern'])}, "
              f"cell {f['cell_w']}x{f['cell_h']}, "
              f"base_kern_milli {f['base_kern_milli']}, "
              f"fixed {f['fixed']}, rgb {f['has_rgb']}")


if __name__ == '__main__':
    main()
