#!/usr/bin/env python3
"""The venues' authored animation: video screens, tickers, projections,
swinging lamps and other props.

An EventTrigger (intro_start, start, excitement_*) plays AnimFilters,
Groups, MatAnims and TransAnims. This resolves what each excitement level
plays on which mesh, and writes port/src/anim_meta.blood for gh.venueanim.
build_mesh_art.py packs the meshes and calls `write_meta`; build_milo_art.py
packs `textures`.

Frames are 30 a second (the Anim rate of the filters; the rate-1 filters'
unit is not proven, see docs/stage_format.md).
"""
import functools
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import milo_scene
import stage_lights

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENUES = stage_lights.VENUES
KINDS = ('geom', 'lighting')
# Bad (and boot), okay, great (and peak or star power): mirrored by
# gh.venueanim.level.
LEVELS = ('bad', 'okay', 'great')
# Left as they were: the festival's flames and Stonehenge's UFO and bats
# already run from mesh_art's sampled tracks.
SKIP = {('stone', 'geom')}
# Of these scenes only the named meshes are animated here: the rest already
# runs from mesh_art's sampled tracks, which cannot flip the flames' textures.
ONLY = {('fest', 'geom'): 'green_flame'}
# Screens without an animation of their own that must be drawn too.
SCREEN_MESHES = ('vidscreen', 'ticker')
# The win effects are not ported.
LEFT_OUT = ('win_', 'ufo')

B_COLOUR, B_ALPHA, B_OFFSET, B_SCALE, B_TEXTURE, B_MOVE = range(6)
FOREVER = 1.0e6


@functools.lru_cache(maxsize=None)
def scene(venue, kind):
    return milo_scene.parse_scene(os.path.join(
        ROOT, 'expanded', 'world', venue, 'og', 'gen', f'{venue}_{kind}.milo_ps2'))


def _times(anim):
    keys = list(anim.get('tex_keys') or [])
    for name in ('rot_keys', 'trans_keys', 'scale_keys'):
        keys += anim.get(name) or []
    for channel in (anim.get('channels') or {}).values():
        keys += channel or []
    return [float(k[-1]) for k in keys]


def _transparent(filt):
    """A filter that hands its input on: the frame runs as it did."""
    if filt.get('scale') != 1.0 or filt.get('offset') or filt.get('start'):
        return False
    return filt.get('tail_u32_a') == 1 or float(filt.get('end') or 0.0) > FOREVER


def window(chain, anim):
    """(lo, span, speed, phase) of the frame `anim` shows below the
    AnimFilters of `chain`, outermost first: at time t (30 a second) the
    frame is lo + (t * speed + phase - lo) mod span, or lo when span is 0."""
    times = _times(anim) or [0.0]
    first, last = min(times), max(times)
    held = None          # the input, once a filter has stopped the clock
    running = None       # (lo, span, speed, phase)
    for filt in chain:
        if _transparent(filt):
            continue
        scale = float(filt.get('scale') or 0.0)
        offset = float(filt.get('offset') or 0.0)
        start = float(filt.get('start') or 0.0)
        end = float(filt.get('end') or 0.0)
        loops = filt.get('tail_u32_a') != 0
        lo = max(offset, start)
        if held is not None:
            x = held * scale + offset
            held = lo + (x - lo) % (end - lo) if loops and end > lo else min(max(x, lo), max(end, lo))
        elif not loops or scale == 0.0 or end <= lo:
            # A range filter's run is long over once the song is on.
            held = lo if scale == 0.0 else max(end, lo)
        else:
            running = (lo, end - lo, scale, offset)
    if held is not None:
        return held, 0.0, 0.0, 0.0
    if running is not None:
        return running
    return first, last - first, 1.0, 0.0


def _triggers(venue):
    out = []
    for kind in KINDS:
        s = scene(venue, kind)
        out += [(kind, milo_scene.parse_eventtrigger(s, o)) for o in s['objects'] if o['type'] == 'EventTrigger']
    return out


@functools.lru_cache(maxsize=None)
def plays(venue, kind):
    """{level: {anim name: (lo, span, speed, phase)}} for one scene."""
    if (venue, kind) in SKIP:
        return {level: {} for level in LEVELS}
    objs = {o['name']: o for o in scene(venue, kind)['objects']}

    def expand(name, chain, seen, out):
        obj = objs.get(name)
        if obj is None or name in seen:
            return
        seen = seen | {name}
        if obj['type'] == 'AnimFilter':
            expand(obj.get('target_anim') or '', chain + [obj], seen, out)
        elif obj['type'] == 'Group':
            for child in obj.get('children') or []:
                expand(child, chain, seen, out)
        elif obj['type'] in ('TransAnim', 'MatAnim'):
            out.append((obj, chain))

    result = {}
    for level in LEVELS:
        found = {}
        for event in ('intro_start', 'start', 'excitement_' + level):
            for _kind, trigger in _triggers(venue):
                if trigger['event'] != event:
                    continue
                for name in trigger['anims']:
                    leaves = []
                    expand(name, [], frozenset(), leaves)
                    for anim, chain in leaves:
                        found[anim['name']] = window(chain, anim)
        result[level] = found
    return result


def _parents(objects):
    out = {}
    for o in objects:
        if o['type'] == 'Group':
            for child in o.get('children') or []:
                out.setdefault(child, o['name'])
    return out


def _chain(parents, name):
    out = []
    while name and name not in out:
        out.append(name)
        name = parents.get(name)
    return out


@functools.lru_cache(maxsize=None)
def bindings(venue, kind):
    """{mesh name: {level: [(anim name, window)]}} for one scene."""
    objects = scene(venue, kind)['objects']
    objs = {o['name']: o for o in objects}
    parents = _parents(objects)
    out = {}
    levels = plays(venue, kind)
    for mesh in objects:
        if mesh['type'] != 'Mesh' or not mesh['name'].startswith(ONLY.get((venue, kind), '')):
            continue
        above = _chain(parents, mesh['name'])
        per = {}
        for level in LEVELS:
            mine = []
            for name, when in levels[level].items():
                anim = objs[name]
                target = anim.get('target') or ''
                if anim['type'] == 'MatAnim' and target == mesh.get('material'):
                    mine.append((name, when))
                elif anim['type'] == 'TransAnim' and target in above:
                    mine.append((name, when))
            per[level] = mine
        if any(per.values()):
            out[mesh['name']] = per
    return out


def meshes(venue, kind):
    """Mesh names build_mesh_art must pack for this scene, in TOC order."""
    bound = bindings(venue, kind)
    return [o['name'] for o in scene(venue, kind)['objects']
            if o['type'] == 'Mesh' and o.get('vertex_count', 0) + len(o.get('rep_name') or '')
            and not o['name'].startswith(LEFT_OUT)
            and (o['name'] in bound or kind == 'lighting' and o['name'].startswith(SCREEN_MESHES))]


def textures(venue, kind):
    """(Tex filenames of the screens' frames, of the other bound materials)."""
    s = scene(venue, kind)
    objs = {o['name']: o for o in s['objects']}
    frames, plain = set(), set()
    for name in meshes(venue, kind):
        mat = objs.get(objs[name].get('material') or '')
        if mat is not None:
            plain.add(mat.get('texture') or '')
    bound = bindings(venue, kind).values()
    used = {a for per in bound for level in per.values() for a, _when in level}
    for level in plays(venue, kind).values():
        for anim_name in (a for a in level if a in used):
            frames.update(tex for tex, _time in objs[anim_name].get('tex_keys') or [])

    def files(names):
        return {objs[n]['filename'] for n in names
                if n in objs and objs[n].get('embedded') and objs[n].get('filename')}

    return files(frames), files(plain - frames)


# ---------------------------------------------------------------- meta

def _compose(a, b):
    out = [0.0] * 12
    for c in range(3):
        for r in range(3):
            out[c * 3 + r] = sum(a[k * 3 + r] * b[c * 3 + k] for k in range(3))
    for r in range(3):
        out[9 + r] = sum(a[k * 3 + r] * b[9 + k] for k in range(3)) + a[9 + r]
    return out


def move_keys(obj, anim, when):
    """[(12 floats of the world offset, frame)] over the window of `anim`,
    or [] when it never leaves the saved pose."""
    import build_mesh_art as art
    local = art._matrix_cols(obj.get('transform'), 'local')
    world = art._matrix_cols(obj.get('transform'), 'world')
    if local is None:
        return []
    if world is None or art._is_zero_matrix(world):
        world = local
    inverse = art._cols_inverse(world)
    parent_inverse = art._cols_inverse(local)
    if inverse is None or parent_inverse is None:
        return []
    parent = _compose(world, parent_inverse)
    lo, span, _speed, _phase = when
    count = 1 if span <= 0.0 else min(96, int(span / 2.0) + 2)
    keys = []
    identity = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0, 0, 0, 0]
    moved = False
    for i in range(count):
        frame = lo + (span * i / (count - 1) if count > 1 else 0.0)
        offset = _compose(_compose(parent, art._local_from_anim(obj, anim, frame)), inverse)
        moved = moved or any(abs(a - b) > 1e-3 for a, b in zip(offset, identity))
        keys.append((offset, frame))
    return keys if moved else []


def write_meta(mesh_index, tex_index, path=None):
    """`mesh_index(venue, kind, name)` is a mesh_art instance, `tex_index(
    venue, Tex filename)` a milo_art texture, or None."""
    keys, binds, bind_ids, items = [], [], {}, {}

    def bind(venue, kind, obj_by_name, anim, when):
        key = (venue, kind, anim['name'], when)
        if key in bind_ids:
            return bind_ids[key]
        found = []

        def add(code, rows):
            if not rows:
                return
            binds.append((code, len(keys), len(rows), when))
            for row in rows:
                keys.extend(row)
            found.append(len(binds) - 1)

        if anim['type'] == 'TransAnim':
            target = obj_by_name.get(anim.get('target') or '')
            if target is not None:
                add(B_MOVE, [o + [f] for o, f in move_keys(target, anim, when)])
        else:
            channels = anim.get('channels') or {}
            add(B_COLOUR, channels.get('color_rgba'))
            add(B_ALPHA, channels.get('alpha'))
            add(B_OFFSET, [[k[0], k[1], k[-1]] for k in channels.get('tex_offset') or []])
            add(B_SCALE, [[k[0], k[1], k[-1]] for k in channels.get('tex_scale') or []])
            frames = []
            for tex, time in anim.get('tex_keys') or []:
                filename = (obj_by_name.get(tex) or {}).get('filename') or tex
                index = tex_index(venue, filename)
                if index is not None:
                    frames.append([float(index), float(time)])
            add(B_TEXTURE, frames)
        bind_ids[key] = found
        return found

    for venue in VENUES:
        for kind in KINDS:
            obj_by_name = {o['name']: o for o in scene(venue, kind)['objects']}
            for name, per in bindings(venue, kind).items():
                mesh = mesh_index(venue, kind, name)
                if mesh is None:
                    continue
                refs = [[b for anim, when in per[level]
                         for b in bind(venue, kind, obj_by_name, obj_by_name[anim], when)]
                        for level in LEVELS]
                if any(refs):
                    items[mesh] = refs

    order = sorted(items)
    start, refs = [0], []
    for mesh in order:
        for level in items[mesh]:
            refs += level
            start.append(len(refs))

    lines = ['namespace anim_meta', '', "// Generated by tools/venue_anim.py from the venues'",
             '// EventTriggers, AnimFilters, MatAnims and TransAnims.', '']

    def arr(name, typ, vals, per=12):
        lines.append(f'pub const {name}: [{typ}; {len(vals)}] = [')
        for i in range(0, len(vals), per):
            row = []
            for v in vals[i:i + per]:
                if typ == 'f32':
                    t = f'{v:.4f}'.rstrip('0')
                    t = t + '0' if t.endswith('.') else t
                    row.append('0.0' if t == '-0.0' else t)
                else:
                    row.append(f'{v}{typ}')
            lines.append('    ' + ', '.join(row) + ',')
        lines.append(']')

    lines.append('/// Animated mesh_art instances, ascending.')
    arr('MESH', 'u32', order)
    lines.append('/// Per mesh and level (bad, okay, great), its first entry of REF.')
    arr('START', 'u32', start)
    arr('REF', 'u32', refs, 16)
    lines.append('/// Per binding: channel, first float of KEY, keys.')
    arr('BIND', 'u32', [x for code, at, n, _w in binds for x in (code, at, n)], 9)
    lines.append('/// Per binding: the frame window lo, span, speed, phase.')
    arr('WINDOW', 'f32', [x for _c, _a, _n, when in binds for x in when], 8)
    lines.append('/// Values then frame: colour 5, alpha 2, uv offset and scale 3,')
    lines.append('/// texture 2, world offset matrix 13 floats.')
    arr('KEY', 'f32', [float(x) for x in keys], 13)
    path = path or os.path.join(ROOT, 'port/src/anim_meta.blood')
    with open(path, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    print(f'{path}: {len(order)} animated meshes, {len(binds)} bindings, {len(keys)} key floats')
