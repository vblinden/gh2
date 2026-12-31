#!/usr/bin/env python3
"""Emit exact 960x540 UI layout constants from the original Milo scenes.

Parses the original PS2 UI scenes with tools/milo_scene.py (the same
parser behind docs/milo_scene_findings.md and /tmp/milo_renders/*.json)
and writes port/src/ui_layout_meta.blood (namespace ui_layout_meta):
per-screen background/poster/paper/mesh rectangles, button stacks and
label centres mapped from the original 640x480 world space
(X[-320,320] Z[-240,240]) to the port's 960x540 frame:

    x_screen = 480 + 1.5 * X
    y_screen = 270 - 1.125 * Z

Meshes with vertex_count == 0 borrow their rep mesh geometry (the
milo_scene renderer pattern): bounds are the rep vertices transformed
by the mesh's own world matrix.  Wall tiles give the UV-repeat tile
size and the screen origin of the first tile covering the frame
(original walls extend past the visible area).  Label/button centres
are the objects' world translations; box widths/heights are the
parsed tail w/h mapped by the same scales.  Button box heights for
the port's clickable BandButtons are (minimum centre stride - 4):
the original glyph rows are text-only, so the port keeps boxes that
fit the exact centre spacing without overlapping.

Deterministic: fixed curated object order, integer rounding via
round-half-to-even on the exact float bounds (Python round()).

Usage: python3 tools/build_ui_layout.py
"""
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build_ui_assets as bui
from milo_scene import parse_scene, _apply

ROOT = bui.ROOT
OUT = os.path.join(ROOT, 'port/src/ui_layout_meta.blood')

SX0, SXK = 480.0, 1.5
SY0, SYK = 270.0, 1.125


def sx(x):
    return SX0 + SXK * x


def sy(z):
    return SY0 - SYK * z


def mesh_bounds(scene, mesh):
    """World X/Z bounds of a mesh, resolving vc=0 rep instances."""
    wb = mesh.get('world_bounds')
    if wb:
        return wb['min'], wb['max']
    rep_name = mesh.get('rep_name') or ''
    by_name = {o['name']: o for o in scene['objects']}
    rep = by_name.get(rep_name)
    if rep is None or not rep.get('_verts'):
        return None
    cols = mesh['transform']['world']['columns']
    pts = [_apply(cols, tuple(v[0:3])) for v in rep['_verts']]
    xs = [p[0] for p in pts]
    zs = [p[2] for p in pts]
    return [min(xs), 0.0, min(zs)], [max(xs), 0.0, max(zs)]


def rect_of(scene, mesh_name):
    by_name = {o['name']: o for o in scene['objects']}
    mesh = by_name.get(mesh_name)
    if mesh is None:
        raise RuntimeError(f'mesh {mesh_name} not found')
    b = mesh_bounds(scene, mesh)
    if b is None:
        raise RuntimeError(f'mesh {mesh_name} has no bounds')
    (x0, _y0, z0), (x1, _y1, z1) = b
    x = round(sx(x0))
    y = round(sy(z1))
    w = round(sx(x1) - sx(x0))
    h = round(sy(z0) - sy(z1))
    tex = ''
    mats = {o['name']: o for o in scene['objects'] if o['type'] == 'Mat'}
    mat = mats.get(mesh.get('material') or '')
    if mat:
        tex = mat.get('texture') or ''
    return (x, y, w, h), tex, mat


def wall_tile(scene, mesh_name):
    """(tile_w, tile_h, origin_x, origin_y) in screen px for a UV-repeat wall."""
    by_name = {o['name']: o for o in scene['objects']}
    mesh = by_name[mesh_name]
    (x0, _y0, z0), (x1, _y1, z1) = mesh_bounds(scene, mesh)
    mats = {o['name']: o for o in scene['objects'] if o['type'] == 'Mat'}
    uv = mats[mesh['material']]['uv_scale_inferred']
    tile_w_world = (x1 - x0) / float(uv[0])
    tile_h_world = (z1 - z0) / float(uv[1])
    tile_w = round(tile_w_world * SXK)
    tile_h = round(tile_h_world * SYK)
    ox = round(sx(x0))
    while ox + tile_w > 0:
        ox -= tile_w
    oy = round(sy(z1))
    while oy + tile_h > 0:
        oy -= tile_h
    return tile_w, tile_h, ox, oy


def centre_of(scene, obj_name):
    by_name = {o['name']: o for o in scene['objects']}
    obj = by_name.get(obj_name)
    if obj is None:
        raise RuntimeError(f'object {obj_name} not found')
    tf = obj.get('transform') or {}
    world = (tf.get('world') or {}).get('translation') or [0, 0, 0]
    if all(v == 0 for v in world):
        world = (tf.get('local') or {}).get('translation') or world
    return round(sx(float(world[0]))), round(sy(float(world[2]))), obj


def box_of(obj):
    tail = obj.get('tail') or {}
    w = tail.get('f32_at_4_w')
    if w is None:
        return 0, 0
    return round(float(w) * SXK), round(float(tail.get('f32_at_8_h') or 0) * SYK)


# ---------------------------------------------------------------------------
# Text/BandLabel/BandButton records (TEXTREC_* arrays in the meta).
#
# Size derivation (documented inference, following the milo_scene.py
# renderer formulas that produced the reference renders in
# /tmp/milo_renders): S_world (engine text size in world units) is
#   Text:       tail float[8] (size) * |Z axis|
#   BandLabel:  tail scale * |Z axis| * 18
#   BandButton: tail box_h * tail f32_at_12 * |Z axis|
# font_art text sizes then convert S_world so the engine cell height
# (S * cell_h/cell_w) lands on screen: SIZE_Y = S_world*1.125*cell_w/
# cell_h, SIZE_X = S_world*1.5*cell_w/cell_h (the 1.5/1.125 frame
# stretch). BandButtons additionally fit-to-box-width (their text is
# scaled into the authored box in the panel system) and same-scene
# button stacks are stride-capped so glyph ink cannot overlap the
# next row (the raw BandButton formula over-estimates, per
# docs/milo_scene_graph.md section 12). Alignment flags decode as
# low-5-bits horizontal (1 left, 2 centre, 4 right) [inferred].
# ---------------------------------------------------------------------------

TEXTREC_SCENES = [
    'splash', 'main', 'loading', 'endgame', 'sel_song',
    'sel_song_quickplay', 'sel_difficulty', 'career', 'sel_venue',
    'button', 'list_song', 'list_song2', 'stars', 'helpbar',
]
KIND_TEXT, KIND_LABEL, KIND_BUTTON = 0, 1, 2


def _blood_int_array(path, name):
    m = re.search(rf'(?m)^pub const {name}:.*?=\s*\[(.*?)\n\]', open(path).read(), re.S)
    if not m:
        return []
    return [int(v) for v in re.findall(r'-?\d+', m.group(1))]


def _blood_str_array(path, name):
    m = re.search(rf'(?m)^pub const {name}:.*?=\s*\[(.*?)\n\]', open(path).read(), re.S)
    if not m:
        return []
    return re.findall(r'"([^"]*)"', m.group(1))


def _face_tables():
    meta = os.path.join(ROOT, 'port/src/font_art_meta.blood')
    ids = _blood_str_array(meta, 'FACE_IDS')
    return (ids,
            _blood_int_array(meta, 'FACE_CELL_W'),
            _blood_int_array(meta, 'FACE_CELL_H'))


def _mesh_scene_index():
    meta = os.path.join(ROOT, 'port/src/mesh_art_meta.blood')
    ids = _blood_str_array(meta, 'SCENE_IDS')
    return {s.split('/')[-1]: i for i, s in enumerate(ids)}


_FACE_METRICS_CACHE = {}


def _face_metrics(expanded, stem):
    """(advance_by_code, cap_h_native) for a font stem via milo_font."""
    if stem in _FACE_METRICS_CACHE:
        return _FACE_METRICS_CACHE[stem]
    adv, cap_h = {}, None
    path = os.path.join(expanded, 'ui/gen', stem + '.milo_ps2')
    if stem and os.path.isfile(path):
        try:
            import milo_font
            _r, fonts = milo_font.load_fonts(path)
            if fonts:
                f = fonts[0]
                for g in f.get('glyphs') or []:
                    adv[g['code']] = float(g.get('advance') or 0.0)
                    if g['code'] == 65 and g.get('ink_bbox_px'):
                        ib = g['ink_bbox_px']
                        cap_h = float(ib[3] - ib[1])
        except Exception:
            pass
    _FACE_METRICS_CACHE[stem] = (adv, cap_h)
    return adv, cap_h


def _esc(s):
    s = ' '.join(str(s).split('\n'))
    s = s.replace('\\', '\\\\').replace('"', '\\"')
    return ''.join(c if 32 <= ord(c) < 127 else '?' for c in s)


def _mag(v):
    return math.sqrt(sum(float(x) ** 2 for x in v)) if v else 0.0


def _clamp255(x):
    return int(round(max(0.0, min(1.0, float(x))) * 255.0))


def text_records(expanded, scenes_by_stem):
    face_ids, cell_ws, cell_hs = _face_tables()
    face_index = {f: i for i, f in enumerate(face_ids)}
    scene_index = _mesh_scene_index()
    records = []
    for stem in TEXTREC_SCENES:
        scene = scenes_by_stem.get(stem)
        if scene is None:
            continue
        sidx = scene_index.get(stem, -1)
        for obj in scene['objects']:
            typ = obj['type']
            if typ not in ('Text', 'BandLabel', 'BandButton'):
                continue
            kind = {'Text': KIND_TEXT, 'BandLabel': KIND_LABEL,
                    'BandButton': KIND_BUTTON}[typ]
            tf = obj.get('transform') or {}
            world = tf.get('world') or {}
            local = tf.get('local') or {}
            m = world if _mag(world.get('columns') and
                              [c for col in world['columns'] for c in col]) > 0 else local
            cols = m.get('columns') or [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]]
            trans = m.get('translation') or [0, 0, 0]
            xa, za = cols[0], cols[2]
            magx = _mag(xa) or 1.0
            magz = _mag(za) or 1.0
            cx, cy = round(sx(float(trans[0]))), round(sy(float(trans[2])))
            rot = math.degrees(math.atan2(-float(xa[2]) * SYK, float(xa[0]) * SXK))
            font_raw = (obj.get('font') or '')
            if font_raw.endswith('.font'):
                font_raw = font_raw[:-5]
            face = face_index.get(font_raw, -1)
            if face >= 0:
                cell_w, cell_h = cell_ws[face], cell_hs[face]
            else:
                cell_w, cell_h = 29, 36  # helveticablack stand-in
            tail = obj.get('tail') or {}
            if kind == KIND_TEXT:
                fl = tail.get('floats') or [1, 1, 1, 1, 0, 1, 0, 0, 1, 0]
                colour = fl[0:4]
                s_world = float(fl[8] if len(fl) > 8 else 1.0) * magz
                box_w_world = float(fl[4]) * magx if len(fl) > 4 and float(fl[4]) > 0 else 0.0
                box_h_world = s_world * cell_h / cell_w
                align_raw = obj.get('align_u32') or 0
            elif kind == KIND_LABEL:
                colour = tail.get('color_rgba_at_49') or [1, 1, 1, 1]
                s_world = float(tail.get('f32_at_12_scale') or 1.0) * magz * 18.0
                box_w_world = float(tail.get('f32_at_4_w') or 0) * magx
                box_h_world = float(tail.get('f32_at_8_h') or 0) * magz
                align_raw = tail.get('u32_at_16_align') or 0
            else:
                colour = [1, 1, 1, 1]
                s_world = (float(tail.get('f32_at_8_h') or 15.0)
                           * float(tail.get('f32_at_12') or 1.0) * magz)
                box_w_world = float(tail.get('f32_at_4_w') or 0) * magx
                box_h_world = float(tail.get('f32_at_8_h') or 0) * magz
                align_raw = tail.get('u32_at_16_align') or 0
            size_x = s_world * SXK * cell_w / cell_h
            size_y = s_world * SYK * cell_w / cell_h
            text = obj.get('text') or ''
            if kind == KIND_BUTTON and text:
                adv, _cap = _face_metrics(expanded, font_raw)
                adv_sum = 0.0
                for ch in text:
                    code = ord(ch)
                    a = adv.get(code)
                    if a is None and 97 <= code <= 122:
                        a = adv.get(code - 32)  # caps-only faces
                    adv_sum += a if a else 0.5
                iso_box_w = float(tail.get('f32_at_4_w') or 0) * magz * SXK
                est_w = adv_sum * size_x
                if est_w > iso_box_w > 0:
                    f = iso_box_w / est_w
                    size_x *= f
                    size_y *= f
            low = int(align_raw) & 31
            align_h = 0 if low == 1 else (2 if low == 4 else 1)
            packed = (_clamp255(colour[0]) | (_clamp255(colour[1]) << 8)
                      | (_clamp255(colour[2]) << 16))
            records.append({
                'scene': sidx, 'kind': kind, 'name': obj['name'],
                'face': face, 'text': text, 'cx': cx, 'cy': cy,
                'box_w': round(box_w_world * SXK), 'box_h': round(box_h_world * SYK),
                'size_x': max(1, round(size_x)), 'size_y': max(1, round(size_y)),
                'colour': packed, 'align_h': align_h,
                'rot_milli': round(rot * 1000.0),
                '_cell_w': cell_w, '_cell_h': cell_h, '_font': font_raw,
            })
    # Stride cap: same-scene BandButtons sorted by cy; scale glyphs so
    # estimated ink height fits 85% of the nearest centre stride.
    from collections import defaultdict
    by_scene = defaultdict(list)
    for r in records:
        if r['kind'] == KIND_BUTTON:
            by_scene[r['scene']].append(r)
    for sidx, btns in by_scene.items():
        btns.sort(key=lambda r: r['cy'])
        for i, r in enumerate(btns):
            strides = []
            if i > 0:
                strides.append(r['cy'] - btns[i - 1]['cy'])
            if i + 1 < len(btns):
                strides.append(btns[i + 1]['cy'] - r['cy'])
            strides = [s for s in strides if s > 0]
            if not strides:
                continue
            _adv, cap_h = _face_metrics(expanded, r['_font'])
            if cap_h is None:
                cap_h = r['_cell_h'] * 0.72
            ink = cap_h * r['size_y'] / r['_cell_w']
            limit = min(strides) * 0.85
            if ink > limit > 0:
                f = limit / ink
                r['size_x'] = max(1, round(r['size_x'] * f))
                r['size_y'] = max(1, round(r['size_y'] * f))
    return records


def main():
    expanded = bui.find_expanded()

    def load(stem):
        path = os.path.join(expanded, 'ui/gen', stem + '.milo_ps2')
        if not os.path.isfile(path):
            raise RuntimeError(f'original scene missing: {path}')
        return parse_scene(path)

    scenes = {s: load(s) for s in (
        'splash', 'main', 'loading', 'endgame', 'sel_song',
        'sel_song_quickplay', 'sel_difficulty', 'career', 'sel_venue')}
    rec_scenes = dict(scenes)
    for s in TEXTREC_SCENES:
        if s not in rec_scenes:
            rec_scenes[s] = load(s)
    records = text_records(expanded, rec_scenes)

    lines = []
    lines.append('namespace ui_layout_meta')
    lines.append('')
    lines.append('// Generated by tools/build_ui_layout.py from the original')
    lines.append('// PS2 UI scenes (tools/milo_scene.py; see')
    lines.append('// docs/milo_scene_findings.md). Do not edit by hand.')
    lines.append('// World X[-320,320] Z[-240,240] maps to 960x540 as')
    lines.append('// x = 480 + 1.5*X, y = 270 - 1.125*Z. Rects are')
    lines.append('// (x, y, w, h) of the mesh world bounds (vc=0 rep')
    lines.append('// instances resolved through their rep geometry);')
    lines.append('// label/button points are world-translation centres.')
    lines.append('// Button box heights are min centre stride - 4 (the')
    lines.append('// originals are text-only glyph rows; the port keeps')
    lines.append('// clickable boxes that fit the exact centre spacing).')
    lines.append('')
    lines.append('pub const SCREEN_W: i32 = 960')
    lines.append('pub const SCREEN_H: i32 = 540')
    lines.append('')

    def emit_rect(prefix, scene, mesh_name, comment=''):
        (x, y, w, h), tex, _mat = rect_of(scene, mesh_name)
        if comment:
            lines.append(f'// {comment}')
        lines.append(f'pub const {prefix}_X: i32 = {x}')
        lines.append(f'pub const {prefix}_Y: i32 = {y}')
        lines.append(f'pub const {prefix}_W: i32 = {w}')
        lines.append(f'pub const {prefix}_H: i32 = {h}')
        return (x, y, w, h), tex

    def emit_centre(prefix, scene, obj_name):
        cx, cy, _obj = centre_of(scene, obj_name)
        lines.append(f'pub const {prefix}_CX: i32 = {cx}')
        lines.append(f'pub const {prefix}_CY: i32 = {cy}')
        return cx, cy

    def emit_label(prefix, scene, obj_name):
        cx, cy, obj = centre_of(scene, obj_name)
        bw, bh = box_of(obj)
        lines.append(f'pub const {prefix}_CX: i32 = {cx}')
        lines.append(f'pub const {prefix}_CY: i32 = {cy}')
        lines.append(f'pub const {prefix}_BOX_W: i32 = {bw}')
        lines.append(f'pub const {prefix}_BOX_H: i32 = {bh}')
        return cx, cy

    def emit_wall(prefix, scene, mesh_name):
        tw, th, ox, oy = wall_tile(scene, mesh_name)
        lines.append(f'pub const {prefix}_TILE_W: i32 = {tw}')
        lines.append(f'pub const {prefix}_TILE_H: i32 = {th}')
        lines.append(f'pub const {prefix}_ORIGIN_X: i32 = {ox}')
        lines.append(f'pub const {prefix}_ORIGIN_Y: i32 = {oy}')

    def emit_buttons(prefix, scene, names):
        cxs, cys, ws = [], [], []
        for n in names:
            cx, cy, obj = centre_of(scene, n)
            bw, _bh = box_of(obj)
            cxs.append(cx)
            cys.append(cy)
            ws.append(bw)
        strides = [cys[i + 1] - cys[i] for i in range(len(cys) - 1)]
        box_h = min(strides) - 4
        lines.append(f'pub const {prefix}_BTN_COUNT: u32 = {len(names)}u32')
        lines.append(f'pub const {prefix}_BTN_CX: [i32; {len(names)}] = ['
                     + ', '.join(str(v) for v in cxs) + ']')
        lines.append(f'pub const {prefix}_BTN_CY: [i32; {len(names)}] = ['
                     + ', '.join(str(v) for v in cys) + ']')
        lines.append(f'pub const {prefix}_BTN_W: [i32; {len(names)}] = ['
                     + ', '.join(str(v) for v in ws) + ']')
        lines.append(f'pub const {prefix}_BTN_H: i32 = {box_h}')
        return cxs, cys, ws

    # --- splash ---
    lines.append('// splash.milo_ps2 (splash.view)')
    emit_wall('SPLASH_WALL', scenes['splash'], 'main_wall.mesh')
    emit_rect('SPLASH_POSTER', scenes['splash'], 'splash_poster.mesh')
    emit_rect('SPLASH_TAPE1', scenes['splash'], 'cp_maskingtape1.mesh')
    emit_rect('SPLASH_TAPE5', scenes['splash'], 'cp_maskingtape5.mesh')
    emit_rect('SPLASH_LIGHT', scenes['splash'], 'light.mesh')
    emit_label('SPLASH_PROMPT', scenes['splash'], 'splash_press_start.lbl')
    emit_label('SPLASH_LEGAL', scenes['splash'], 'splash_legal.lbl')
    lines.append('')

    # --- main ---
    lines.append('// main.milo_ps2 (main.view; template SONG/VENUE/')
    lines.append('// DIFFICULTY texts and the cheat label are hidden at')
    lines.append('// runtime and intentionally not emitted)')
    emit_wall('MAIN_WALL', scenes['main'], 'main_wall.mesh')
    emit_rect('MAIN_POSTER', scenes['main'], 'mainmenu.mesh')
    emit_rect('MAIN_TAPE3', scenes['main'], 'mm_maskingtape3.mesh')
    emit_rect('MAIN_TAPE4', scenes['main'], 'mm_maskingtape4.mesh')
    emit_rect('MAIN_FLYER1', scenes['main'], 'mm_flyers1.mesh')
    emit_rect('MAIN_FLYER2', scenes['main'], 'mm_flyers2.mesh')
    emit_rect('MAIN_STICKER1', scenes['main'], 'mm_stickers1.mesh')
    emit_rect('MAIN_STICKER2', scenes['main'], 'mm_stickers2.mesh')
    emit_buttons('MAIN', scenes['main'], [
        'main_career.btn', 'main_quickspin.btn', 'main_multiplayer.btn',
        'main_tutorial.btn', 'main_options.btn'])
    lines.append('')

    # --- loading ---
    lines.append('// loading.milo_ps2 (loading.grp; rest pose — the')
    lines.append('// tape/wing/word TransAnim motion is port-fluttered')
    lines.append('// around these rects, tips stay verbatim port text)')
    emit_rect('LOADING_WALL', scenes['loading'], 'load_wall.mesh')
    emit_rect('LOADING_CASSETTE', scenes['loading'], 'tape.mesh')
    emit_rect('LOADING_WING_L', scenes['loading'], 'wing2.mesh')
    emit_rect('LOADING_WING_R', scenes['loading'], 'wing1.mesh')
    emit_rect('LOADING_WORD', scenes['loading'], 'loading_word.mesh')
    emit_rect('LOADING_READY', scenes['loading'], 'ready.mesh')
    emit_label('LOADING_TIP', scenes['loading'], 'tip.lbl')
    lines.append('')

    # --- endgame ---
    lines.append('// endgame.milo_ps2 (newspaper.grp + newspaper_buttons.grp)')
    emit_wall('ENDGAME_WALL', scenes['endgame'], 'me_wall.mesh')
    emit_rect('ENDGAME_NEWS', scenes['endgame'], 'me_newspaper.mesh')
    emit_rect('ENDGAME_LOGO', scenes['endgame'], 'newspaper_logo.mesh')
    emit_rect('ENDGAME_PHOTO', scenes['endgame'], 'winner_photo0.mesh')
    emit_rect('ENDGAME_PCTBAR', scenes['endgame'], 'percentbar_p1.mesh')
    emit_rect('ENDGAME_BTNS_STRIP', scenes['endgame'], 'newspaper_buttons.mesh')
    emit_rect('ENDGAME_TAPE1', scenes['endgame'], 'me_maskingtape1.mesh')
    emit_rect('ENDGAME_TAPE2', scenes['endgame'], 'me_maskingtape2.mesh')
    emit_rect('ENDGAME_TAPE3', scenes['endgame'], 'me_maskingtape3.mesh')
    emit_rect('ENDGAME_TAPE4', scenes['endgame'], 'me_maskingtape4.mesh')
    emit_label('ENDGAME_HEADLINE', scenes['endgame'], 'endgame_headline.lbl')
    emit_label('ENDGAME_SONG', scenes['endgame'], 'endgame_song_data.lbl')
    emit_label('ENDGAME_STARS', scenes['endgame'], 'endgame_review_data.lbl')
    emit_label('ENDGAME_PCT_LBL', scenes['endgame'], 'endgame_percent.lbl')
    emit_label('ENDGAME_PCT_DATA', scenes['endgame'], 'endgame_percent_data.lbl')
    emit_label('ENDGAME_SCORE_LBL', scenes['endgame'], 'endgame_score.lbl')
    emit_label('ENDGAME_SCORE_DATA', scenes['endgame'], 'endgame_score_data.lbl')
    emit_label('ENDGAME_DIFF_LBL', scenes['endgame'], 'endgame_diff.lbl')
    emit_label('ENDGAME_DIFF_DATA', scenes['endgame'], 'endgame_diff_data.lbl')
    emit_label('ENDGAME_STREAK', scenes['endgame'], 'endgame_streak_data.lbl')
    _cx, _cy, cont = centre_of(scenes['endgame'], 'me_continue.btn')
    _mcx, _mcy, more = centre_of(scenes['endgame'], 'me_morestats.btn')
    bw, bh = box_of(cont)
    lines.append(f'pub const ENDGAME_CONTINUE_CX: i32 = {_cx}')
    lines.append(f'pub const ENDGAME_CONTINUE_CY: i32 = {_cy}')
    lines.append(f'pub const ENDGAME_MORESTATS_CX: i32 = {_mcx}')
    lines.append(f'pub const ENDGAME_MORESTATS_CY: i32 = {_mcy}')
    lines.append(f'pub const ENDGAME_BTN_W: i32 = {bw}')
    lines.append(f'pub const ENDGAME_BTN_H: i32 = {bh}')
    lines.append('')

    # --- sel_song / quickplay ---
    lines.append('// sel_song.milo_ps2 + sel_song_quickplay.milo_ps2')
    lines.append('// (ss_paper.view at Z=-310; pages stack at rest pose,')
    lines.append('// the port keeps its dynamic row panels inset on the')
    lines.append('// exact paper X/width. bigwall tile from ss_bigwall.mat')
    lines.append('// UV repeat 3x12.)')
    emit_wall('SETLIST_BIGWALL', scenes['sel_song'], 'ss_bigwall.mesh')
    _r, _t = emit_rect('SETLIST_TOP', scenes['sel_song'], 'setlist_top.mesh')
    _r, _t = emit_rect('SETLIST_PAGE1', scenes['sel_song'], 'setlist1.mesh')
    emit_rect('SETLIST_DOODLE9', scenes['sel_song_quickplay'], 'doodle9.mesh')
    lines.append('')

    # --- sel_difficulty ---
    lines.append('// sel_difficulty.milo_ps2 (sd_buttons.view)')
    emit_rect('DIFF_POSTER', scenes['sel_difficulty'], 'poster.mesh')
    emit_rect('DIFF_TAPE1', scenes['sel_difficulty'], 'tape1.mesh')
    emit_rect('DIFF_TAPE5', scenes['sel_difficulty'], 'tape5.mesh')
    emit_buttons('DIFF', scenes['sel_difficulty'], [
        'sd_diff1.btn', 'sd_diff2.btn', 'sd_diff3.btn', 'sd_diff4.btn'])
    emit_label('DIFF_HELP', scenes['sel_difficulty'], 'sd_select.lbl')
    lines.append('')

    # --- career ---
    lines.append('// career.milo_ps2 (cm_buttons.view bottom-right column;')
    lines.append('// cm_* info labels left/centre)')
    emit_rect('CAREER_POSTER', scenes['career'], 'poster_bottom.mesh')
    emit_rect('CAREER_TAPE3', scenes['career'], 'mm_maskingtape3.mesh')
    emit_rect('CAREER_TAPE4', scenes['career'], 'mm_maskingtape4.mesh')
    emit_buttons('CAREER', scenes['career'], [
        'cm_letsrock.btn', 'cm_hero.btn', 'cm_guitar.btn', 'cm_store.btn'])
    emit_label('CAREER_BAND', scenes['career'], 'cm_band.lbl')
    emit_label('CAREER_CHAR_TITLE', scenes['career'], 'cm_featuring.lbl')
    emit_label('CAREER_CHAR', scenes['career'], 'cm_char.lbl')
    emit_label('CAREER_GUITAR_TITLE', scenes['career'], 'cm_playing.lbl')
    emit_label('CAREER_GUITAR', scenes['career'], 'cm_guitar.lbl')
    emit_label('CAREER_GUITAR_SKIN', scenes['career'], 'cm_guitar_skin.lbl')
    emit_label('CAREER_TITLE', scenes['career'], 'cm_career_title.lbl')
    emit_label('CAREER_DIFF', scenes['career'], 'cm_career.lbl')
    emit_label('CAREER_CASH_TITLE', scenes['career'], 'cm_cash_title.lbl')
    emit_label('CAREER_CASH', scenes['career'], 'cm_cash.lbl')
    lines.append('')

    # --- sel_venue ---
    lines.append('// sel_venue.milo_ps2: 3D carousel (venue quad rest')
    lines.append('// poses sit at large negative Z/Y under TransAnim')
    lines.append('// control, so no flat map rect is derivable). Only')
    lines.append('// the sv_tape.view corner tapes are flat-screen.')
    emit_rect('VENUE_TAPE4', scenes['sel_venue'], 'sv_maskingtape4.mesh')
    emit_rect('VENUE_TAPE5', scenes['sel_venue'], 'sv_maskingtape5.mesh')
    lines.append('')

    # --- Text/BandLabel/BandButton records (TEXTREC_*) ---
    lines.append('// Original Text/BandLabel/BandButton records for every')
    lines.append('// curated UI scene (TOC order per scene): packed')
    lines.append('// font_art face index (-1 = unknown face, drawn with')
    lines.append('// helveticablack), raw authored text (locale tokens')
    lines.append('// unresolved), screen centre/box in px, font_art')
    lines.append('// SIZE_X/SIZE_Y text sizes (see text_records in')
    lines.append('// tools/build_ui_layout.py), packed RGB colour')
    lines.append('// (r | g<<8 | b<<16; buttons carry no colour in')
    lines.append('// their tail, so white), decoded horizontal align')
    lines.append('// (0 left, 1 centre, 2 right) and screen rotation')
    lines.append('// in milli-degrees. Drawn live by gh.ui_mesh_text.')
    n = len(records)
    lines.append(f'pub const TEXTREC_COUNT: u32 = {n}u32')

    def emit_rec_array(name, typ, key, fmt=str):
        vals = [r[key] for r in records]
        lines.append(f'pub const TEXTREC_{name}: [{typ}; {n}] = [')
        for i in range(0, n, 8):
            lines.append('    ' + ', '.join(fmt(v) for v in vals[i:i + 8]) + ',')
        lines.append(']')

    emit_rec_array('SCENE', 'u32', 'scene')
    emit_rec_array('KIND', 'u32', 'kind')
    emit_rec_array('FACE', 'i32', 'face')
    emit_rec_array('CX', 'i32', 'cx')
    emit_rec_array('CY', 'i32', 'cy')
    emit_rec_array('BOX_W', 'i32', 'box_w')
    emit_rec_array('BOX_H', 'i32', 'box_h')
    emit_rec_array('SIZE_X', 'i32', 'size_x')
    emit_rec_array('SIZE_Y', 'i32', 'size_y')
    emit_rec_array('COLOUR', 'u32', 'colour')
    emit_rec_array('ALIGN_H', 'u32', 'align_h')
    emit_rec_array('ROT_MILLI', 'i32', 'rot_milli')
    lines.append(f'pub const TEXTREC_NAME: [str; {n}] = [')
    for r in records:
        lines.append(f'    "{_esc(r["name"])}",')
    lines.append(']')
    lines.append(f'pub const TEXTREC_TEXT: [str; {n}] = [')
    for r in records:
        lines.append(f'    "{_esc(r["text"])}",')
    lines.append(']')
    lines.append('')

    lines.append('test "ui_layout_meta rects inside frame and stacks ordered" {')
    lines.append('    assert SCREEN_W == 960 && SCREEN_H == 540')
    lines.append('    assert SPLASH_POSTER_X >= 0 && SPLASH_POSTER_Y >= 0')
    lines.append('    assert SPLASH_POSTER_X + SPLASH_POSTER_W <= SCREEN_W')
    lines.append('    assert SPLASH_POSTER_Y + SPLASH_POSTER_H <= SCREEN_H')
    lines.append('    assert MAIN_POSTER_X >= 0 && MAIN_POSTER_Y >= 0')
    lines.append('    assert DIFF_POSTER_W > 0 && CAREER_POSTER_W > 0')
    lines.append('    assert ENDGAME_NEWS_W > 0 && ENDGAME_PHOTO_W > 0')
    lines.append('    assert ENDGAME_PHOTO_X + ENDGAME_PHOTO_W <= ENDGAME_PCTBAR_X + 40')
    lines.append('    assert ENDGAME_CONTINUE_CY < ENDGAME_MORESTATS_CY')
    lines.append('    assert ENDGAME_CONTINUE_CX > ENDGAME_PHOTO_X + ENDGAME_PHOTO_W')
    lines.append('    assert SETLIST_PAGE1_W == SETLIST_TOP_W')
    lines.append('    assert SETLIST_PAGE1_X == SETLIST_TOP_X')
    lines.append('    let i = 0u64')
    lines.append('    while i + 1u64 < MAIN_BTN_COUNT.to_u64() {')
    lines.append('        assert MAIN_BTN_CY[i] < MAIN_BTN_CY[i + 1u64]')
    lines.append('        assert MAIN_BTN_CY[i + 1u64] - MAIN_BTN_CY[i] >= MAIN_BTN_H')
    lines.append('        i += 1u64')
    lines.append('    }')
    lines.append('    let j = 0u64')
    lines.append('    while j + 1u64 < DIFF_BTN_COUNT.to_u64() {')
    lines.append('        assert DIFF_BTN_CY[j] < DIFF_BTN_CY[j + 1u64]')
    lines.append('        assert DIFF_BTN_CY[j + 1u64] - DIFF_BTN_CY[j] >= DIFF_BTN_H')
    lines.append('        j += 1u64')
    lines.append('    }')
    lines.append('    let k = 0u64')
    lines.append('    while k + 1u64 < CAREER_BTN_COUNT.to_u64() {')
    lines.append('        assert CAREER_BTN_CY[k] < CAREER_BTN_CY[k + 1u64]')
    lines.append('        assert CAREER_BTN_CY[k + 1u64] - CAREER_BTN_CY[k] >= CAREER_BTN_H')
    lines.append('        k += 1u64')
    lines.append('    }')
    lines.append('    assert MAIN_BTN_W[1u64] > MAIN_BTN_W[4u64]')
    lines.append('    assert SPLASH_WALL_TILE_W > 0 && SPLASH_WALL_TILE_H > 0')
    lines.append('    assert SPLASH_WALL_ORIGIN_X <= 0 && SPLASH_WALL_ORIGIN_Y <= 0')
    lines.append('    assert ENDGAME_WALL_TILE_W > 0 && SETLIST_BIGWALL_TILE_W > 0')
    lines.append('}')

    def rec_idx(scene_stem, name):
        si = _mesh_scene_index().get(scene_stem, -99)
        for i, r in enumerate(records):
            if r['scene'] == si and r['name'] == name:
                return i
        raise RuntimeError(f'record {scene_stem}/{name} not generated')

    lines.append('')
    lines.append('test "ui_layout_meta text records carry original fonts sizes and rotation" {')
    lines.append(f'    assert TEXTREC_COUNT == {len(records)}u32')
    lines.append('    assert TEXTREC_COUNT > 60u32')
    checks = [
        # (scene stem, object name, kind, face, text)
        ('splash', 'splash_press_start.lbl', 1, 8, 'splash_anybutton'),
        ('splash', 'splash_legal.lbl', 1, 1, 'splash_legal'),
        ('main', 'main_career.btn', 2, 16, 'CAREER'),
        ('main', 'main_quickspin.btn', 2, 16, 'QUICK_PLAY'),
        ('sel_difficulty', 'sd_diff1.btn', 2, 13, 'easy'),
        ('sel_difficulty', 'sd_diff4.btn', 2, 13, 'expert'),
        ('endgame', 'endgame_headline.lbl', 1, 10, None),
        ('endgame', 'me_continue.btn', 2, 0, 'CONTINUE'),
        ('loading', 'tip.lbl', 1, 15, None),
        ('career', 'cm_letsrock.btn', 2, 16, 'CM_PLAY_LIVE_SHOW'),
        ('list_song', 'list.txt', 0, 15, None),
        ('button', 'button.txt', 0, 3, 'TEST'),
        ('helpbar', 'help_bar.txt', 0, 1, 'help text'),
    ]
    for stem, name, kind, face, text in checks:
        i = rec_idx(stem, name)
        lines.append(f'    assert TEXTREC_NAME[{i}u64] == "{_esc(name)}"')
        lines.append(f'    assert TEXTREC_KIND[{i}u64] == {kind}u32')
        lines.append(f'    assert TEXTREC_FACE[{i}u64] == {face}i32')
        if text is not None:
            lines.append(f'    assert TEXTREC_TEXT[{i}u64] == "{_esc(text)}"')
        lines.append(f'    assert TEXTREC_SIZE_X[{i}u64] > 0 && TEXTREC_SIZE_Y[{i}u64] > 0')
    # splash prompt centre is the exact label centre (480, 399).
    i = rec_idx('splash', 'splash_press_start.lbl')
    lines.append(f'    assert TEXTREC_CX[{i}u64] == 480 && TEXTREC_CY[{i}u64] == 399')
    # Difficulty buttons sit at authored rotations (+5..8 degrees).
    i = rec_idx('sel_difficulty', 'sd_diff1.btn')
    lines.append(f'    assert TEXTREC_ROT_MILLI[{i}u64] > 5000 && TEXTREC_ROT_MILLI[{i}u64] < 11000')
    # Endgame labels are rotated -2 degrees (newspaper slant).
    i = rec_idx('endgame', 'endgame_headline.lbl')
    lines.append(f'    assert TEXTREC_ROT_MILLI[{i}u64] <= -1000 && TEXTREC_ROT_MILLI[{i}u64] >= -2500')
    # Every record has a usable size; faces are packed or the -1 fallback.
    lines.append('    let k = 0u64')
    lines.append('    while k < TEXTREC_COUNT.to_u64() {')
    lines.append('        assert TEXTREC_SIZE_X[k] > 0 && TEXTREC_SIZE_Y[k] > 0')
    lines.append('        assert TEXTREC_FACE[k] >= -1i32 && TEXTREC_FACE[k] < 19i32')
    lines.append('        k += 1u64')
    lines.append('    }')
    lines.append('}')

    with open(OUT, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    print('wrote', OUT, len(lines), 'lines from expanded', expanded)


if __name__ == '__main__':
    main()
