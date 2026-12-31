#!/usr/bin/env python3
"""Pack decoded CamShot director shots into port/src/venue_shots_meta.blood.

Reads the eight venue CamShot libraries (world/<venue>/gen/<venue>.milo_ps2)
with tools/milo_scene.py's parse_camshot (property DataNode stream +
frame-list header + pose-anchored camera frames; layout and validation
in docs/milo_animation_format.md section 11) and emits the wide
gameplay shots the Blood venue director cycles through:

  * props.special == 0 (director specials INTRO/WIN/LOSE/... excluded),
  * props.distance == "far" (balcony / floor-far establishing shots --
    the same families the static venue cameras were calibrated
    between; near/closeup/behind band shots are not backdrop cameras),
  * props.solo != "only".

For each kept shot the meta records the director gating properties
(distance/facing/solo enums + flag bits + force_char_lod), the shot
category string, and the first/last camera frames: eye (pose
translation), forward (pose Y column) and up (pose Z column) in milo
coordinates, plus the frame FOV float immediately before the pose
(0 = engine default; the Blood director clamps/substitutes).

Venue indices follow songs.VENUE_OF order (battle 0, small1 1,
small2 2, big 3, theatre 4, fest 5, arena 6, stone 7); shots keep
TOC order within each venue. The output is deterministic and the
tool is idempotent. The _coop/_mp CamShot variants are not packed
(the base library is the single-player director pool; the variants
carry the same families for multiplayer splits).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import milo_scene  # noqa: E402
import build_ui_assets as bui  # noqa: E402

VENUES = ['battle', 'small1', 'small2', 'big', 'theatre', 'fest',
          'arena', 'stone']

DISTANCE_ENUM = {'null': 0, 'near': 1, 'far': 2, 'closeup': 3, 'behind': 4}
FACING_ENUM = {'null': 0, 'left': 1, 'right': 2}
SOLO_ENUM = {'ok': 0, 'only': 1, 'never': 2}

# SHOT_FLAGS bits (mirror gh.scene_render.SHOT_FLAG_*).
FLAG_BITS = (
    ('special', 1),
    ('hide_crowd', 2),
    ('walk_ok', 4),
    ('starpower_ok', 8),
    ('far_starpower_ok', 16),
    ('jump_ok', 32),
    ('low_excitement_ok', 64),
    ('crowd_face_camera', 128),
)


def _f(v):
    return float(v) if v is not None else 0.0


def collect(expanded):
    shots = []
    for venue_idx, venue in enumerate(VENUES):
        path = os.path.join(expanded, 'world', venue, 'gen',
                            f'{venue}.milo_ps2')
        if not os.path.isfile(path):
            raise RuntimeError(f'venue CamShot library missing: {path}')
        scene = milo_scene.parse_scene(path)
        for o in scene['objects']:
            if o['type'] != 'CamShot':
                continue
            props = o.get('props') or {}
            if props.get('special', 0):
                continue
            if props.get('distance') != 'far':
                continue
            if props.get('solo') == 'only':
                continue
            frames = o.get('frames') or []
            if not frames:
                continue
            first, last = frames[0], frames[-1]

            def pose_parts(fr):
                cols = fr['pose']['columns']  # X, Y, Z, T
                eye = [_f(x) for x in cols[3]]
                fwd = [_f(x) for x in cols[1]]
                up = [_f(x) for x in cols[2]]
                return eye, fwd, up

            eye0, fwd0, up0 = pose_parts(first)
            eye1, fwd1, up1 = pose_parts(last)
            flags = 0
            for key, bit in FLAG_BITS:
                if props.get(key):
                    flags |= bit
            shots.append({
                'venue': venue_idx,
                'name': o['name'],
                'category': o.get('category_inferred') or '',
                'distance': DISTANCE_ENUM.get(props.get('distance'), 0),
                'facing': FACING_ENUM.get(props.get('facing'), 0),
                'solo': SOLO_ENUM.get(props.get('solo'), 0),
                'flags': flags,
                'force_lod': int(props.get('force_char_lod', -1)),
                'bad_waypoints': int(len(props.get('bad_waypoints') or [])),
                'frame_count': len(frames),
                'eye0': eye0, 'fwd0': fwd0, 'up0': up0,
                'eye1': eye1, 'fwd1': fwd1, 'up1': up1,
                'fov0': _f(first.get('fov_inferred')),
                'fov1': _f(last.get('fov_inferred')),
                'interp_ms': int(round(_f(first.get('interp_duration_inferred')) * 1000.0)),
                'focus0': (first.get('focus_strings') or [''])[0],
                'focus1': (last.get('focus_strings') or [''])[0],
            })
    return shots


def _fmt_floats(lines, name, vals3):
    flat = [x for triple in vals3 for x in triple]
    lines.append(f'pub const {name}: [f32; {len(flat)}] = [')
    for i in range(0, len(flat), 6):
        lines.append('    ' + ', '.join(repr(float(v)) for v in flat[i:i + 6]) + ',')
    lines.append(']')


def _fmt_ints(lines, name, vals, typ='u32'):
    lines.append(f'pub const {name}: [{typ}; {len(vals)}] = [')
    for i in range(0, len(vals), 16):
        lines.append('    ' + ', '.join(str(v) for v in vals[i:i + 16]) + ',')
    lines.append(']')


def _fmt_strs(lines, name, vals):
    lines.append(f'pub const {name}: [str; {len(vals)}] = [')
    for v in vals:
        lines.append('    "' + v.replace('\\', '\\\\').replace('"', '\\"') + '"')
    lines.append(']')


def write_meta(shots, path):
    lines = []
    lines.append('namespace venue_shots_meta')
    lines.append('')
    lines.append('// Generated by tools/build_venue_shots.py from the')
    lines.append('// decoded CamShot libraries (world/<venue>/gen/'
                 '<venue>.milo_ps2).')
    lines.append('// Do not edit by hand. Format and validation: '
                 'docs/milo_animation_format.md section 11.')
    lines.append('// Only wide gameplay shots are packed (special=0, '
                 'distance=far,')
    lines.append('// solo != only); the Blood director '
                 '(gh.scene_render.venue_director_*) cycles them. '
                 'Poses are the')
    lines.append('// first/last authored frames in milo coordinates '
                 '(eye=T, forward=Y,')
    lines.append('// up=Z columns); FOV is the pre-pose float (0 = '
                 'engine default).')
    lines.append('')
    lines.append(f'pub const SHOT_COUNT: u64 = {len(shots)}u64')
    _fmt_ints(lines, 'SHOT_VENUE', [s['venue'] for s in shots])
    _fmt_strs(lines, 'SHOT_NAMES', [s['name'] for s in shots])
    _fmt_strs(lines, 'SHOT_CATEGORIES', [s['category'] for s in shots])
    _fmt_ints(lines, 'SHOT_DISTANCE', [s['distance'] for s in shots])
    _fmt_ints(lines, 'SHOT_FACING', [s['facing'] for s in shots])
    _fmt_ints(lines, 'SHOT_SOLO', [s['solo'] for s in shots])
    _fmt_ints(lines, 'SHOT_FLAGS', [s['flags'] for s in shots])
    _fmt_ints(lines, 'SHOT_FORCE_LOD', [s['force_lod'] for s in shots], 'i32')
    _fmt_ints(lines, 'SHOT_BAD_WAYPOINTS', [s['bad_waypoints'] for s in shots])
    _fmt_ints(lines, 'SHOT_FRAME_COUNT', [s['frame_count'] for s in shots])
    _fmt_ints(lines, 'SHOT_INTERP_MS', [s['interp_ms'] for s in shots])
    _fmt_floats(lines, 'SHOT_EYE0', [s['eye0'] for s in shots])
    _fmt_floats(lines, 'SHOT_FWD0', [s['fwd0'] for s in shots])
    _fmt_floats(lines, 'SHOT_UP0', [s['up0'] for s in shots])
    _fmt_floats(lines, 'SHOT_EYE1', [s['eye1'] for s in shots])
    _fmt_floats(lines, 'SHOT_FWD1', [s['fwd1'] for s in shots])
    _fmt_floats(lines, 'SHOT_UP1', [s['up1'] for s in shots])
    lines.append(f'pub const SHOT_FOV0: [f32; {len(shots)}] = [')
    for i in range(0, len(shots), 6):
        lines.append('    ' + ', '.join(repr(float(s['fov0'])) for s in shots[i:i + 6]) + ',')
    lines.append(']')
    lines.append(f'pub const SHOT_FOV1: [f32; {len(shots)}] = [')
    for i in range(0, len(shots), 6):
        lines.append('    ' + ', '.join(repr(float(s['fov1'])) for s in shots[i:i + 6]) + ',')
    lines.append(']')
    _fmt_strs(lines, 'SHOT_FOCUS0', [s['focus0'] for s in shots])
    _fmt_strs(lines, 'SHOT_FOCUS1', [s['focus1'] for s in shots])
    with open(path, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')


def main():
    expanded = bui.find_expanded()
    shots = collect(expanded)
    out = os.path.join(bui.PORT, 'src/venue_shots_meta.blood')
    write_meta(shots, out)
    per_venue = [0] * len(VENUES)
    for s in shots:
        per_venue[s['venue']] += 1
    print('venue_shots', len(shots), 'shots; per venue:',
          {VENUES[i]: per_venue[i] for i in range(len(VENUES))})
    print('wrote', out)


if __name__ == '__main__':
    main()
