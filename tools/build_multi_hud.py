#!/usr/bin/env python3
"""Bake the two-player HUD scenes into port/src/multi_hud_meta.blood.

The versus lead meter (lead_meter.milo) and the co-op crowd meter, star tube,
streak display and score counter become const arrays: vertices in the renderer's
space (milo x, z, -y) with each mesh's rest matrix applied (see SPACE), plus texture id,
blend and colour. Slides, needles and lamp rules live in multi_hud.blood.

    python3 tools/build_multi_hud.py [--expanded expanded]
"""
import argparse
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_mesh_art  # noqa: E402
import build_milo_art  # noqa: E402
import milo_scene  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCENES = ['lead_meter', 'coop_crowd_meter', 'coop_star', 'coop_streak_display', 'coop_score', 'hud_vs']
# The only meshes taken from a scene.
ONLY = {'hud_vs': {'spraypaint.mesh', 'spraypaint1.mesh'}}
# Kept in their own space ('none') or their group's ('local'): they are posed
# at run time.
SPACE = {'multi_hud_arrow.mesh': 'none', 'rock_needle.mesh': 'local',
         'spraypaint.mesh': 'local', 'spraypaint1.mesh': 'local'}
# Hidden or replaced by the game in every mode, or drawn by nothing.
SKIP = {
    'coop_crowd_meter': {'vu_needle_led.mesh'},
    # Depth-only masks: multi_hud.blood narrows lightning_in.mesh instead.
    'coop_star': {'lightning_in_mask_lft.mesh', 'lightning_in_mask_rgt.mesh'},
}
# Shown by the game, not by the file.
SHOW_GROUPS = {'star_meter_fill.grp'}
SHOW = {
    'coop_star': {'lightning_in.mesh'},
    'lead_meter': {'multi_hud_glow_right.mesh'},
    'coop_streak_display': {'streakbreak_left.mesh', 'streakbreak_right.mesh'},
}


def packed_texture_ids():
    text = open(os.path.join(ROOT, 'port/src/milo_art_meta.blood')).read()
    return set(re.findall(r'"([a-z0-9_]+)"', text))


def texture_id(stem, name, tex, packed):
    for category in ('localized2', 'hud'):
        for n in (tex.get('filename') if tex else None, name):
            q = build_milo_art._qualified_id(category, stem, n) if n else None
            if q in packed:
                return q
    raise RuntimeError(f'{stem}: texture {name} is not packed in milo_art')


def draw_order(scene):
    """Group child lists depth first, then whatever no group lists."""
    by_name = {o['name']: o for o in scene['objects']}
    listed = {c for o in scene['objects'] if o['type'] == 'Group' for c in o.get('children') or []}
    out, seen = [], set()

    def visit(name):
        o = by_name.get(name)
        if o is None or name in seen:
            return
        seen.add(name)
        if o['type'] == 'Mesh':
            out.append(o)
        elif o['type'] == 'Group' and (name in SHOW_GROUPS or milo_scene.draw_showing(scene, o)):
            for c in o.get('children') or []:
                visit(c)

    for o in scene['objects']:
        if o['type'] == 'Group' and o['name'] not in listed:
            visit(o['name'])
    for o in scene['objects']:
        if o['type'] == 'Mesh' and o['name'] not in listed:
            visit(o['name'])
    return out


def mesh_anim_keys(scene, name):
    """MeshAnim vertex positions: [(frame, [(x, y, z)...])...]."""
    obj = next(o for o in scene['objects'] if o['name'] == name)
    seg = milo_scene.segment(scene, obj)
    n = struct.unpack_from('<I', seg, 25)[0]
    p = 29 + n
    count = struct.unpack_from('<I', seg, p)[0]
    p += 4
    keys = []
    for _ in range(count):
        verts = struct.unpack_from('<I', seg, p)[0]
        p += 4
        pts = [struct.unpack_from('<3f', seg, p + i * 12) for i in range(verts)]
        p += verts * 12
        keys.append((struct.unpack_from('<f', seg, p)[0], pts))
        p += 4
    return keys


IDENTITY = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]


def to_r3d(p):
    return p[0], p[2], -p[1]


def collect(expanded):
    packed = packed_texture_ids()
    meshes, verts, indices, warp = [], [], [], []
    for si, stem in enumerate(SCENES):
        scene = milo_scene.parse_scene(os.path.join(expanded, 'hud/gen', stem + '.milo_ps2'))
        objs = scene['objects']
        by_name = {o['name']: o for o in objs}
        mesh_by_name = {o['name']: o for o in objs if o['type'] == 'Mesh'}
        scene_meshes = []
        for o in draw_order(scene):
            name = o['name']
            if stem in ONLY and name not in ONLY[stem]:
                continue
            if name in SKIP.get(stem, ()):
                continue
            if not milo_scene.draw_showing(scene, o) and name not in SHOW.get(stem, ()):
                continue
            src, idx, _ = build_mesh_art._resolve_geom_source(o, mesh_by_name)
            mat = by_name.get(o.get('material') or '')
            if not src or mat is None:
                continue
            blend, _env, _prelit, cut = milo_scene.mat_render_flags(scene, mat)
            if blend == 0:
                continue
            world = build_mesh_art._matrix_cols(o['transform'], 'world')
            if build_mesh_art._is_zero_matrix(world):
                world = build_mesh_art._matrix_cols(o['transform'], 'local')
            depth = sum(build_mesh_art._apply_cols(world, tuple(float(x) for x in v[:3]))[1] for v in src) / len(src)
            if SPACE.get(name) == 'none':
                world = IDENTITY
            elif SPACE.get(name) == 'local':
                world = build_mesh_art._matrix_cols(o['transform'], 'local')
            tex = mat.get('texture') or ''
            scale = [float(x) for x in mat.get('uv_scale_inferred') or [1.0, 1.0]]
            rec = {
                'scene': si, 'name': name, 'blend': blend, 'cut': int(bool(cut)),
                'tex': texture_id(stem, tex, by_name.get(tex), packed) if tex else '',
                'color': [float(x) for x in mat['color_a_f32_17_32'][:4]],
                'depth': depth, 'v0': len(verts), 'vn': len(src), 'i0': len(indices), 'in': len(idx), 'warp': -1,
            }
            for v in src:
                p = to_r3d(build_mesh_art._apply_cols(world, tuple(float(x) for x in v[:3])))
                verts.append((*p, float(v[10]) * scale[0], float(v[11]) * scale[1], float(v[9])))
            indices.extend(int(i) for i in idx)
            anim = name[:-5] + '.msnm'
            if anim in by_name:
                rec['warp'] = len(warp)
                keys = mesh_anim_keys(scene, anim)
                first, last = keys[0], keys[-1]
                assert len(first[1]) == len(src), (name, len(first[1]), len(src))
                print(f'  {name}: fill frames {[round(k[0], 2) for k in keys]}')
                # Frames 0, 1 and 100. Two-key anims have no key at 1.
                mid = keys[1] if len(keys) > 2 else None
                for i in range(len(src)):
                    a = to_r3d(build_mesh_art._apply_cols(world, first[1][i]))
                    c = to_r3d(build_mesh_art._apply_cols(world, last[1][i]))
                    b = (to_r3d(build_mesh_art._apply_cols(world, mid[1][i])) if mid
                         else tuple(a[k] + (c[k] - a[k]) / 100 for k in range(3)))
                    warp.append((*a, *b, *c))
            scene_meshes.append(rec)
        # Painter's order: the far mesh first. File order already works for
        # the lead meter once its outline goes behind the frame, and for the
        # flat displays (glow, frame, digits).
        if stem == 'lead_meter':
            scene_meshes.sort(key=lambda r: r['name'] != 'multi_hud_outline.mesh')
        elif stem not in ('coop_streak_display', 'coop_score'):
            scene_meshes.sort(key=lambda r: -round(r['depth'], 2))
        meshes.extend(scene_meshes)
    return meshes, verts, indices, warp


def fnum(x):
    s = f'{x:.5f}'.rstrip('0')
    if s in ('-0.', '0.'):
        return '0.0'
    return s + '0' if s.endswith('.') else s


def table(name, typ, vals, per=16):
    out = [f'pub const {name}: [{typ}; {len(vals)}] = [']
    out += ['    ' + ', '.join(vals[i:i + per]) + ',' for i in range(0, len(vals), per)]
    return '\n'.join(out + [']', ''])


def emit(meshes, verts, indices, warp):
    out = ['namespace multi_hud_meta', '',
           '// Generated by tools/build_multi_hud.py from expanded/hud/gen/*.milo_ps2.',
           '// Do not edit by hand.', '',
           f'pub const MESH_COUNT: u64 = {len(meshes)}u64', '']
    out.append(table('NAMES', 'str', [f'"{m["name"]}"' for m in meshes], 6))
    out.append(table('TEXTURES', 'str', [f'"{m["tex"]}"' for m in meshes], 4))
    for label, key in (('SCENE', 'scene'), ('BLEND', 'blend'), ('CUT', 'cut'), ('VERT_START', 'v0'),
                       ('VERT_COUNT', 'vn'), ('INDEX_START', 'i0'), ('INDEX_COUNT', 'in')):
        out.append(table(label, 'u32', [str(m[key]) for m in meshes]))
    out.append('/// First row of WARP, or -1.')
    out.append(table('WARP_START', 'i32', [str(m['warp']) for m in meshes]))
    out.append('/// r, g, b, a per mesh.')
    out.append(table('COLORS', 'f32', [fnum(c) for m in meshes for c in m['color']], 8))
    out.append('/// x, y, z, u, v, alpha per vertex.')
    out.append(table('VERTS', 'f32', [fnum(c) for v in verts for c in v], 12))
    out.append(table('INDICES', 'u16', [str(i) for i in indices], 24))
    out.append('/// Star tube glow: position at fill frames 0, 1 and 100 per vertex.')
    out.append(table('WARP', 'f32', [fnum(c) for w in warp for c in w], 9))
    return '\n'.join(out).rstrip() + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--expanded', default=os.path.join(ROOT, 'expanded'))
    ap.add_argument('--out', default=os.path.join(ROOT, 'port/src/multi_hud_meta.blood'))
    args = ap.parse_args()
    data = collect(args.expanded)
    with open(args.out, 'w') as f:
        f.write(emit(*data))
    meshes, verts, indices, _ = data
    print(f'{args.out}: {len(meshes)} meshes, {len(verts)} vertices, {len(indices) // 3} triangles')


if __name__ == '__main__':
    main()
