#!/usr/bin/env python3
"""The venues' lighting scenes (world/<venue>/og/gen/<venue>_lighting).

Decodes the Spotlights, their state in every LightPreset keyframe, the lamp
and effect meshes and the fire and spark ParticleSys, and writes
port/src/lamp_meta.blood. build_mesh_art.py packs the meshes and calls
`write_meta`; build_milo_art.py packs `texture_stems`.
"""
import functools
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import milo_scene
import stage_lights
import venue_anim

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENUES = stage_lights.VENUES
NONE = 0xffffffff

# Lamp dressing and effect meshes drawn besides the lamp cans. Left out:
# the win effects. Animated meshes (screens, tickers, projections, paper
# aeroplanes) come from venue_anim.
PROPS = re.compile(r'^(cop_lights|lamp_swing|spark_|spot_blurcle|neon_|floor_glow|lightbank|floor_hot|SPOT_circl'
                   r'|flare_fra|stage_light|lightning|bonfire)')
# Emitters drawn: fire, electrical sparks and their smoke, and dry ice.
# Left out: stone's bats and UFO, and the win sparkles.
EMITTERS = re.compile(r'^(electric_fire|electric_spark|dry_ice)')
# Conditions of a prop or emitter, mirrored by gh.lamps.
COND_STATE, COND_FIRE, COND_SPARK = 0, 1, 2
# Loop of the sparks' emit keys (electrical_outlet_sparking.filt 0..200).
SPARK_LOOP = 200.0


@functools.lru_cache(maxsize=None)
def scene(venue):
    return milo_scene.parse_scene(os.path.join(
        ROOT, 'expanded', 'world', venue, 'og', 'gen', venue + '_lighting.milo_ps2'))


def _by_name(venue):
    return {o['name']: o for o in scene(venue)['objects']}


def _world(obj):
    t = obj.get('transform') or {}
    cols = (t.get('world') or {}).get('columns')
    if not cols or all(c == 0.0 for col in cols for c in col):
        cols = (t.get('local') or {}).get('columns')
    return [float(c) for col in cols for c in col]


def _strings(data):
    """(offset, string) of every length-prefixed printable string."""
    out, i = [], 0
    while i + 4 <= len(data):
        n, = struct.unpack_from('<I', data, i)
        if 0 < n < 64 and i + 4 + n <= len(data) and all(32 <= c < 127 for c in data[i + 4:i + 4 + n]):
            out.append((i, data[i + 4:i + 4 + n].decode()))
            i += 4 + n
        else:
            i += 1
    return out


def parse_spotlight(s, obj):
    """Spotlight rev 20: transform, then f32, f32, u32 n and n beams
    (u8, length, far radius, near radius, 3 softness, material, offset
    along the axis, two angles in degrees), the can group and the target;
    the flare, lens, spot material and extra meshes follow."""
    seg = milo_scene.segment(s, obj)
    q = milo_scene._Seq(seg, 147)
    q.string()
    q.floats(2)
    beams = []
    for _ in range(q.u32()):
        q.p += 1
        length, far, near = q.floats(6)[:3]
        mat = q.string()
        offset, pitch, yaw = q.floats(3)
        beams.append({'length': length, 'far': far, 'near': near, 'mat': mat,
                      'offset': offset, 'pitch': pitch, 'yaw': yaw})
    can, target = q.string(), q.string()
    rest = seg[q.p:]
    flare = lens = circle = None
    extra = []
    for i, name in _strings(rest):
        end = i + 4 + len(name)
        if name.endswith('.mesh') and name != 'bone_pelvis.mesh':
            extra.append(name)
        if not name.endswith('.mat'):
            continue
        if 'circle' in name.lower():
            circle = name
        elif name.startswith('flare'):
            flare = (name, struct.unpack_from('<f', rest, end)[0])
        else:
            radius, offset = struct.unpack_from('<2f', rest, i - 8)
            lens = (name, radius, offset)
    cols = list(struct.unpack_from('<12f', seg, 90))  # world transform
    return {'name': obj['name'], 'world': cols, 'beams': beams, 'can': can, 'target': target,
            'flare': flare, 'lens': lens, 'circle': circle, 'extra': extra}


def spots(venue):
    """The venue's Spotlights that show something (not the band's floor shadows)."""
    s = scene(venue)
    out = [parse_spotlight(s, o) for o in s['objects'] if o['type'] == 'Spotlight']
    return [p for p in out if p['can'] or p['flare'] or p['lens']]


def preset_states(s, obj, envs):
    """[{spot name: (intensity, quat, rgb, target)}] per keyframe of a
    LightPreset. A state is f32 intensity, quat, rgb, 4 bytes, string
    target, string bone and 5 flag bytes."""
    seg = milo_scene.segment(s, obj)
    head = struct.pack('<2I', len(envs), len(envs[0])) + envs[0].encode()
    end = seg.rfind(head)
    for start in range(end - 4, 0, -1):
        n, = struct.unpack_from('<I', seg, start)
        if not 0 < n < 200:
            continue
        q = milo_scene._Seq(seg, start + 4)
        try:
            names = [q.string() for _ in range(n)]
        except (ValueError, struct.error):
            continue
        if q.p == end and all(x.endswith('.spot') for x in names):
            break
    else:
        raise ValueError(f"{obj['name']}: no spotlight list")
    frames, pos = [], 29
    count = struct.pack('<I', len(names))
    while True:
        at = seg.find(count, pos, start)
        if at < 0:
            return frames
        try:
            q = milo_scene._Seq(seg, at + 4)
            states = {}
            for name in names:
                v = q.floats(8)
                q.p += 4
                target = q.string()
                q.string()
                q.p += 5
                states[name] = (v[0], v[1:5], v[5:8], target)
            if struct.unpack_from('<I', seg, q.p)[0] != len(envs):
                raise ValueError('not a keyframe')
            frames.append(states)
            pos = q.p
        except (ValueError, struct.error):
            pos = at + 1


def can_meshes(venue, group):
    """Mesh names of a lamp can group, in draw order."""
    objs = _by_name(venue)
    obj = objs.get(group)
    if obj is None:
        return []
    if obj['type'] == 'Mesh':
        return [group] if obj.get('vertex_count') else []
    return [m for child in obj.get('children') or [] for m in can_meshes(venue, child)]


def prop_meshes(venue):
    cans = {m for p in spots(venue) for m in can_meshes(venue, p['can'])}
    animated = set(venue_anim.meshes(venue, 'lighting'))
    return [o['name'] for o in scene(venue)['objects']
            if o['type'] == 'Mesh' and o['name'] not in cans
            and (o.get('vertex_count') and PROPS.match(o['name']) or o['name'] in animated)]


def selected_meshes(venue):
    """Every lighting mesh build_mesh_art packs, in TOC order."""
    keep = {m for p in spots(venue) for m in can_meshes(venue, p['can'])}
    keep.update(prop_meshes(venue))
    return [o['name'] for o in scene(venue)['objects'] if o['type'] == 'Mesh' and o['name'] in keep]


def _group_of(venue):
    parent = {}
    for o in scene(venue)['objects']:
        if o['type'] == 'Group':
            for child in o.get('children') or []:
                parent.setdefault(child, o['name'])
    return parent


def condition(venue, name):
    parent = _group_of(venue)
    seen = set()
    while name and name not in seen:
        seen.add(name)
        if name == 'fire_particles_on.grp':
            return COND_FIRE
        if name in ('electrical_sparks.grp', 'electrical_outlet.grp'):
            return COND_SPARK
        name = parent.get(name)
    return COND_STATE


def _mid(o):
    """(ratio, low RGBA + high RGBA) of the colour in mid life."""
    c = o['c_first11']
    return c[2], c[3:11]


def emitters(venue):
    out = []
    for o in scene(venue)['objects']:
        if o['type'] != 'ParticleSys' or not EMITTERS.match(o['name']) or o['emit_mesh']:
            continue
        ratio, mid = _mid(o)
        f = o['fields']
        if max([f[28], f[32], f[36], f[40]] + ([mid[3], mid[7]] if ratio > 0 else [])) <= 0.0:
            continue
        out.append(o)
    return out


def _fire_textures(venue, mat):
    """[(Tex name, start frame)] of a MatAnim that swaps the material's texture."""
    for o in scene(venue)['objects']:
        if o['type'] == 'MatAnim' and o.get('target') == mat and o.get('tex_keys'):
            return [(name, time) for name, time in o['tex_keys']]
    return []


def _mat_tex(venue, mat):
    obj = _by_name(venue).get(mat or '')
    return obj.get('texture') or '' if obj else ''


def used_textures(venue, meshes=None):
    """Names of the lighting Tex objects anything drawn here needs; `meshes`
    narrows the lamp meshes looked at."""
    mats = []
    for p in spots(venue):
        mats += [b['mat'] for b in p['beams']]
        mats += [p['flare'][0] if p['flare'] else None, p['lens'][0] if p['lens'] else None, p['circle']]
    objs = _by_name(venue)
    mats += [objs[m].get('material') for m in (selected_meshes(venue) if meshes is None else meshes)]
    names = []
    for o in emitters(venue):
        swaps = _fire_textures(venue, o['mat'])
        names += [n for n, _t in swaps]
        if not swaps:
            mats.append(o['mat'])
    names += [_mat_tex(venue, m) for m in mats]
    return sorted({n for n in names if n})


def _stems(venue, names):
    import build_milo_art
    objs = _by_name(venue)
    return {build_milo_art._sanitize(objs[n]['filename']) for n in names
            if n in objs and objs[n].get('filename')}


def _lamp_meshes(venue):
    """The meshes that are lamp dressing whether or not they animate."""
    cans = {m for p in spots(venue) for m in can_meshes(venue, p['can'])}
    objs = _by_name(venue)
    return [n for n in selected_meshes(venue)
            if n in cans or objs[n].get('vertex_count') and PROPS.match(n) and not n.startswith('bonfire')]


def texture_stems(venue):
    """The embedded file stems of the lamps' own textures, for build_milo_art."""
    return tuple(sorted(_stems(venue, used_textures(venue, _lamp_meshes(venue)))))


def animated_texture_stems(venue):
    """Those only the animated and bonfire meshes add: build_milo_art packs
    them at the end of the atlas, so the older indices hold."""
    return tuple(sorted(_stems(venue, used_textures(venue)) - set(texture_stems(venue))))


def shared_texture_stems(venue):
    """Stems of the geometry scene's textures that lamp meshes use: the
    lighting scene only names them."""
    import build_milo_art
    mine = _by_name(venue)
    geom = {o['name']: o for o in venue_anim.scene(venue, 'geom')['objects']}
    out = set()
    for name in selected_meshes(venue):
        mat = mine[name].get('material') or ''
        used = (mine.get(mat) or geom.get(mat) or {}).get('texture') or ''
        tex = geom.get(used)
        if used not in mine and tex is not None and tex.get('embedded') and tex.get('filename'):
            out.add(build_milo_art._sanitize(tex['filename']))
    return tuple(sorted(out))


# ---------------------------------------------------------------- meta

def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _unit(v):
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v] if n > 1e-6 else None


def _byte(x):
    return max(0, min(255, int(round(x * 255.0))))


def write_meta(mesh_index, tex_index, path=None):
    """`mesh_index(venue, name)` is a mesh_art instance, `tex_index(venue,
    Tex name)` a milo_art texture, or None."""
    venue_spot, venue_prop, venue_emit = [0], [0], [0]
    can, spot_f, spot_tex, beam_start, beam_f = [], [], [], [0], []
    state_start, state_colour, state_aim = [], [], []
    aims, aim_ids, rows = [], {}, {}
    prop_mesh, prop_cond, prop_spot = [], [], []
    emit_f, emit_i, rate_keys, tex_keys = [], [], [], []

    def tex(venue, name):
        i = tex_index(venue, name) if name else None
        return NONE if i is None else i

    def aim_id(point):
        key = tuple(round(x, 1) for x in point)
        if key not in aim_ids:
            aim_ids[key] = len(aims)
            aims.append(key)
        return aim_ids[key]

    for venue in VENUES:
        s = scene(venue)
        objs = _by_name(venue)
        mine = spots(venue)
        lenses = {}
        for p in mine:
            cans = [mesh_index(venue, m) for m in can_meshes(venue, p['can'])]
            assert len(cans) <= 2, (venue, p['can'], cans)
            can += cans + [-1] * (2 - len(cans))
            pos = p['world'][9:12]
            axis = _unit(p['world'][3:6]) or [0.0, -1.0, 0.0]
            lens = p['lens']
            offset = lens[2] if lens else (p['beams'][0]['offset'] if p['beams'] else 4.0)
            radius = p['beams'][0]['far'] if p['beams'] else 30.0
            spot_f += pos + axis + [lens[1] if lens else 0.0, offset,
                                    p['flare'][1] if p['flare'] else 0.0, radius]
            spot_tex += [tex(venue, _mat_tex(venue, p['flare'][0]) if p['flare'] else ''),
                         tex(venue, _mat_tex(venue, lens[0]) if lens else ''),
                         tex(venue, _mat_tex(venue, p['beams'][0]['mat']) if p['beams'] else ''),
                         tex(venue, _mat_tex(venue, p['circle']) if p['circle'] else '')]
            for b in p['beams']:
                beam_f += [b['length'], b['far'], b['near'], b['offset'], b['pitch'], b['yaw']]
            beam_start.append(len(beam_f) // 6)
            for mesh in p['extra']:
                lenses[mesh] = len(beam_start) - 2
        venue_spot.append(venue_spot[-1] + len(mine))

        by_name = {o['name']: o for o in s['objects'] if o['type'] == 'LightPreset'}
        for preset in stage_lights.presets(venue):
            obj = by_name[preset['name']]
            envs = milo_scene.parse_lightpreset(s, obj)['envs']
            frames = preset_states(s, obj, envs)
            assert len(frames) == len(preset['frames']), (venue, preset['name'])
            for states in frames:
                row = []
                for p in mine:
                    level, quat, rgb, target = states.get(p['name'], (0.0, [0.0] * 4, [0.0] * 3, ''))
                    pos = p['world'][9:12]
                    t = objs.get(target or p['target'])
                    if t is not None and t.get('transform'):
                        point = _world(t)[9:12]
                    else:
                        d = _unit(stage_lights.quat_y(quat)) if any(quat) else None
                        d = d or _unit(p['world'][3:6]) or [0.0, -1.0, 0.0]
                        point = [pos[i] + 200.0 * d[i] for i in range(3)]
                    colour = (_byte(rgb[0]) | _byte(rgb[1]) << 8 | _byte(rgb[2]) << 16
                              | _byte(level) << 24)
                    row.append((colour, aim_id(point)))
                key = (venue, tuple(row))
                if key not in rows:
                    rows[key] = len(state_colour)
                    state_colour += [c for c, _a in row]
                    state_aim += [a for _c, a in row]
                state_start.append(rows[key])

        for name in prop_meshes(venue):
            index = mesh_index(venue, name)
            if index < 0:
                continue
            prop_mesh.append(index)
            cond = condition(venue, name)
            # Only the sparks themselves wait for the emitter; the outlet
            # they jump from stays.
            if cond == COND_SPARK and not name.startswith('spark'):
                cond = COND_STATE
            prop_cond.append(cond)
            prop_spot.append(lenses.get(name, -1))
        venue_prop.append(len(prop_mesh))

        sparks = {o.get('target'): o for o in s['objects'] if o['type'] == 'ParticleSysAnim'}
        for o in emitters(venue):
            f = o['fields']
            ratio, mid = _mid(o)
            mat = objs[o['mat']]
            blend = milo_scene.mat_render_flags(s, mat)[0]
            swaps = _fire_textures(venue, o['mat']) or [(mat.get('texture'), 0.0)]
            keys = (sparks.get(o['name']) or {}).get('channels')
            keys = keys[2] if keys else []
            emit_f += (_world(o) + f[5:7] + f[7:13] + f[13:15] + f[15:19] + f[19:21] + f[21:23]
                       + f[23:25] + f[25:33] + mid + f[33:41] + [ratio, o['c_first11'][1]] + o['gravity'])
            period = 0.0
            if len(swaps) > 1:
                period = swaps[-1][1] + (swaps[-1][1] - swaps[-2][1])
            emit_i += [o['c_int'], condition(venue, o['name']), _state_bits(venue, o['name']),
                       1 if blend in (2, 4) else 0, len(tex_keys), len(swaps), int(round(period)),
                       len(rate_keys) // 3, len(keys)]
            for name, _time in swaps:
                tex_keys.append(tex(venue, name))
            for k in keys:
                rate_keys += k
        venue_emit.append(len(emit_i) // 9)

    lines = ['namespace lamp_meta', '', "// Generated by tools/lamp_scene.py from the venues'",
             '// lighting scenes. Positions are milo coordinates.', '']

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

    lines.append('/// First spot, prop and emitter of each venue.')
    arr('SPOT_START', 'u32', venue_spot)
    arr('PROP_START', 'u32', venue_prop)
    arr('EMIT_START', 'u32', venue_emit)
    lines.append('/// Two lamp can meshes per spot, -1 = none.')
    arr('CAN', 'i32', can)
    lines.append('/// Per spot: position, rest axis, lens radius, lens offset, flare size')
    lines.append('/// (of the screen), floor circle radius.')
    arr('SPOT', 'f32', spot_f, 10)
    lines.append('/// Per spot: flare, lens, beam and floor circle textures.')
    arr('SPOT_TEX', 'u32', spot_tex, 4)
    arr('BEAM_START', 'u32', beam_start)
    lines.append('/// Per beam: length, far radius, near radius, offset, pitch and yaw (degrees).')
    arr('BEAM', 'f32', beam_f, 6)
    lines.append('/// Per light_meta keyframe, its first spot state.')
    arr('STATE_START', 'u32', state_start)
    lines.append('/// Red, green, blue and intensity (the high byte); the point aimed at.')
    arr('STATE_COLOUR', 'u32', state_colour, 8)
    arr('STATE_AIM', 'u32', state_aim, 16)
    arr('AIM', 'f32', [x for p in aims for x in p], 3)
    lines.append('/// Meshes, their condition and the spot that lights them (-1 none).')
    arr('PROP_MESH', 'u32', prop_mesh)
    arr('PROP_COND', 'u32', prop_cond)
    arr('PROP_SPOT', 'i32', prop_spot)
    lines.append('/// Per emitter: transform (12), life, box (6), speed, pitch, yaw, rate, size,')
    lines.append('/// growth, start, mid and end colour ranges (8 each), mid ratio, shrink ratio,')
    lines.append('/// force (3).')
    arr('EMIT', 'f32', emit_f, 12)
    lines.append('/// Per emitter: most particles, condition, state bits, additive, first texture,')
    lines.append('/// textures, texture loop frames, first rate key, rate keys.')
    arr('EMIT_INT', 'u32', emit_i, 9)
    arr('EMIT_TEX', 'u32', tex_keys)
    lines.append('/// Emit rate keys (low, high, frame).')
    arr('RATE_KEY', 'f32', rate_keys, 3)
    lines.append(f'pub const SPARK_LOOP: f32 = {SPARK_LOOP:.1f}')
    path = path or os.path.join(ROOT, 'port/src/lamp_meta.blood')
    with open(path, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    print(f'{path}: {venue_spot[-1]} spots, {len(state_start)} keyframes, {len(state_colour)} states, '
          f'{len(prop_mesh)} props, {len(emit_i) // 9} emitters')


_STATE_BITS = {}


def _state_bits(venue, name):
    """build_mesh_art's visibility bits for a lighting object."""
    import build_mesh_art
    if venue not in _STATE_BITS:
        s = scene(venue)
        _STATE_BITS[venue] = build_mesh_art._venue_state_masks(s, s, s['objects'])
    return _STATE_BITS[venue].get(name, 0)
