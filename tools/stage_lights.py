#!/usr/bin/env python3
"""Stage lighting tables: every venue's Environs, Lights and LightPresets.

Writes port/src/light_meta.blood. `env_slots` is also used by
build_mesh_art.py, which stores each venue mesh's Environ slot.

A LightPreset (rev 8) is: object header; at 21 u32 rate (0 = 30 fps
frames, 1 = 480 ticks per beat), at 25 u32 keyframe count, then per
keyframe f32 hold, f32 fade_out, u32 n and n Spotlight states, u32 n and n
Environ states, u32 n and n Light states; the three name lists; u8 looping,
category, adjectives, trigger, f32 fade_in, u32 min and max excitement,
u8 manual (keyframes stepped by MIDI notes 48..50), u8 locked.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import milo_scene

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, 'expanded')
VENUES = ['battle', 'small1', 'small2', 'big', 'theatre', 'fest', 'arena', 'stone']
CATEGORIES = {'VERSE': 1, 'CHORUS': 2, 'SOLO': 4, 'VERSECHORUS': 3, 'VERSECHORUSSOLO': 7,
              'INTRO': 8, 'WIN': 16, 'LOSE': 32}
ADJECTIVES = {'flare': 51, 'blackout': 52, 'strobe': 53, 'color1': 54, 'color2': 55, 'sweep': 57}


def scene(venue, kind):
    sub = '' if kind == 'chars' else 'og/'
    return milo_scene.parse_scene(f'{EXP}/world/{venue}/{sub}gen/{venue}_{kind}.milo_ps2')


def quat_y(q):
    """Second row of a Milo quaternion's matrix: where a light points."""
    x, y, z, w = q
    return [2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x)]


def rig(venue, scenes=None):
    """({env: {lights, ambient}}, {light: {color, vec, range, type}}) at rest."""
    envs, lights = {}, {}
    for s in scenes or [scene(venue, k) for k in ('geom', 'lighting', 'chars')]:
        for o in s['objects']:
            if o['type'] == 'Environ':
                envs[o['name']] = milo_scene.parse_environ(s, o)
            elif o['type'] == 'Light':
                light = milo_scene.parse_light(s, o)
                seg = milo_scene.segment(s, o)
                tf = milo_scene.parse_transform(milo_scene.Reader(seg[13:], [], o['name']))
                cols = [float(c) for col in tf['_world_cols'] for c in col]
                light['vec'] = [-c for c in cols[3:6]] if light['type'] == 1 else cols[9:12]
                lights[o['name']] = light
    return envs, lights


def env_slots(venue, scenes=None):
    envs, _lights = rig(venue, scenes)
    names = sorted(envs)
    assert len(names) < 63, names
    return names


def presets(venue):
    s = scene(venue, 'lighting')
    out = []
    for o in s['objects']:
        if o['type'] != 'LightPreset':
            continue
        p = milo_scene.parse_lightpreset(s, o)
        seg = milo_scene.segment(s, o)
        rate, count = struct.unpack_from('<2I', seg, 21)
        frames = p['keyframes']
        assert len(frames) == count, o['name']
        q = milo_scene._Seq(seg, seg.rfind(b'.lit') + 4)
        looping = seg[q.p]
        q.p += 1
        category = q.string()
        adjectives = [q.string() for _ in range(q.u32())]
        q.string()
        fade_in = q.floats(1)[0]
        lo, hi = q.u32(), q.u32()
        manual = seg[q.p]
        if category not in CATEGORIES:
            continue  # encore and campaign-win sets
        out.append({'name': o['name'], 'rate': rate, 'looping': looping, 'manual': manual,
                    'category': CATEGORIES[category], 'fade_in': fade_in, 'lo': lo, 'hi': hi,
                    'adjective': ADJECTIVES[adjectives[0]] if adjectives else 50, 'frames': frames})
    return out


def main():
    env_start, env_lights, light_start, light_kind, light_range = [0], [], [0], [], []
    roles, preset_start, preset, kf_time, kf_data, data = [], [0], [], [], [], []
    most = 0
    for venue in VENUES:
        envs, lights = rig(venue)
        enames, lnames = sorted(envs), sorted(lights)
        for n in enames:
            ids = [lnames.index(x) for x in envs[n]['lights'] if x in lights]
            assert len(ids) <= 4, (venue, n, ids)
            env_lights += ids + [-1] * (4 - len(ids))
        for n in lnames:
            light_kind.append(lights[n]['type'])
            light_range.append(lights[n]['range'])
        char = 'character.env' if 'character.env' in envs else 'char.env'
        drums = 'drummer.env' if 'drummer.env' in envs else 'band.env'
        roles += [enames.index(char), enames.index('band.env'), enames.index('band.env'),
                  enames.index(drums), enames.index('crowd.env')]
        for p in presets(venue):
            preset += [p['category'], p['adjective'], p['lo'], p['hi'], p['manual'], p['looping'],
                       p['rate'], round(p['fade_in']), len(kf_data), len(p['frames'])]
            for f in p['frames']:
                kf_time += [round(f['hold']), round(f['fade'])]
                kf_data.append(len(data))
                for n in enames:
                    data += f['envs'].get(n, envs[n]['ambient'])
                for n in lnames:
                    if n in f['lights']:
                        colour, pos, quat, kind = f['lights'][n]
                        vec = [-c for c in quat_y(quat)] if kind == 1 else pos
                    else:
                        colour, vec = lights[n]['color'], lights[n]['vec']
                    data += list(colour) + list(vec)
        most = max(most, len(enames) * 3 + len(lnames) * 6)
        env_start.append(len(env_lights) // 4)
        light_start.append(len(light_kind))
        preset_start.append(len(preset) // 10)
    lines = ['namespace light_meta', '', '// Generated by tools/stage_lights.py from the',
             '// venues\' Environ, Light and LightPreset objects.', '']

    def arr(name, typ, vals, fmt=str, per=16):
        lines.append(f'pub const {name}: [{typ}; {len(vals)}] = [')
        for i in range(0, len(vals), per):
            lines.append('    ' + ', '.join(fmt(v) + (typ if typ != 'f32' else '') for v in vals[i:i + per]) + ',')
        lines.append(']')

    def fl(v):
        t = f'{v:.3f}'.rstrip('0')
        return '0.0' if t in ('0.', '-0.') else t + ('0' if t.endswith('.') else '')

    lines.append(f'/// Most values one keyframe holds: 3 per Environ, 6 per Light.')
    lines.append(f'pub const STATE_MAX: u64 = {most}u64')
    lines.append('/// First Environ of each venue; ENV_LIGHTS has 4 light slots for each (-1 none).')
    arr('ENV_START', 'u32', env_start)
    arr('ENV_LIGHTS', 'i32', env_lights)
    lines.append('/// Environ slot of guitarist, singer, bassist, drummer and crowd, per venue.')
    arr('ROLE_ENV', 'u32', roles)
    arr('LIGHT_START', 'u32', light_start)
    lines.append('/// 0 point, 1 directional.')
    arr('LIGHT_KIND', 'u32', light_kind)
    arr('LIGHT_RANGE', 'f32', light_range, fl)
    lines.append('/// Per preset: section bits (1 verse, 2 chorus, 4 solo, 8 intro, 16 win, 32 lose),')
    lines.append('/// lighting event code, lowest and highest excitement, manual, looping,')
    lines.append('/// rate (0 = 30 fps, 1 = 480 per beat), fade in, first keyframe, keyframes.')
    arr('PRESET_START', 'u32', preset_start)
    arr('PRESET', 'u32', preset, per=10)
    lines.append('/// Hold and fade-out time of each keyframe.')
    arr('KF_TIME', 'u32', kf_time)
    arr('KF_DATA', 'u32', kf_data)
    lines.append('/// Environ colours, then per light its colour and position (point) or')
    lines.append('/// the direction towards it (directional), in milo axes.')
    arr('STATE', 'f32', data, fl, 12)
    path = os.path.join(ROOT, 'port/src/light_meta.blood')
    open(path, 'w').write('\n'.join(lines) + '\n')
    print(f'{path}: {len(preset) // 10} presets, {len(kf_data)} keyframes, {len(data)} values, state {most}')


if __name__ == '__main__':
    main()
