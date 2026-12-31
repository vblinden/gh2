#!/usr/bin/env python3
"""Build port/src/stage_meta.blood: the original live-stage data.

Sources (all from the extracted disc):
  * world/<venue>/gen/<venue>.milo_ps2        every CamShot, all frames,
    targets, parents, screen offsets, shake, crowd and hide lists
  * world/<venue>/gen/<venue>_chars.milo_ps2  band start Waypoints and
    WorldCrowd instance transforms
  * world/<venue>/gen/<venue>.dtb             camera_durations, intro facing
  * songs/<id>/<id>.mid                       tempo map, bars and the
    band/lighting/crowd text events

Positions stay in milo space (x right, y up-stage, z up). Layouts are
documented in docs/stage_format.md. Deterministic and idempotent.
"""
import glob
import math
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_data  # noqa: E402
import dtb  # noqa: E402
import milo_anim  # noqa: E402
import milo_scene  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, 'expanded')
VENUES = ['battle', 'small1', 'small2', 'big', 'theatre', 'fest', 'arena', 'stone']
MODELS = [f'crowd_male0{i}' for i in range(1, 7)] + [f'crowd_female0{i}' for i in range(1, 6)]
CROWD_SETS = {'crowd': 1, 'crowd_large': 2, 'Crowd_near': 3, 'crowd_left': 4, 'crowd_hill': 5,
              'crowd_right': 6, 'crowd_encore': 7, 'crowd_center': 8}
CATEGORIES = ['INTRO', 'INTRO_FAST', 'INTRO_ENCORE', 'WIN', 'WIN_ENCORE', 'WIN_GAME',
              'WIN_ENCORE_SONG', 'LOSE', 'LIGHTER',
              'flr_near_lft', 'flr_near_rt', 'flr_far_lft', 'flr_far_rt', 'band_POV',
              'balcony_lft', 'balcony_rt', 'SOLO_NEAR', 'SOLO_FAR']
DISTANCE = {'null': 0, 'near': 1, 'far': 2, 'closeup': 3, 'behind': 4}
FACING = {'null': 0, 'left': 1, 'right': 2}
SOLO = {'ok': 0, 'only': 1, 'never': 2}
# camshot.dtb defaults apply when a shot does not carry the property.
FLAGS = (('special', 1, 0), ('hide_crowd', 2, 0), ('walk_ok', 4, 1), ('starpower_ok', 8, 0),
         ('far_starpower_ok', 16, 0), ('jump_ok', 32, 1), ('low_excitement_ok', 64, 1),
         ('crowd_face_camera', 128, 0))
OWNERS = {'': 0, 'guitarist0': 1, 'singer': 2, 'bassist': 3, 'drummer': 4}
BONES = {'': 0, 'bone_spine1.mesh': 1, 'bone_spine2.mesh': 2, 'bone_spine3.mesh': 3,
         'bone_neck.mesh': 4, 'bone_head.mesh': 5, 'spot_neck_fret20.mesh': 6,
         'spot_neck_fret09.mesh': 7, 'spot_neck_fret01.mesh': 8}
EXCITE = ['kExcitementBoot', 'kExcitementBad', 'kExcitementOkay', 'kExcitementGreat', 'kExcitementPeak']
PATH_SAMPLES = 12

TEXT_EVENTS = {
    ('BAND DRUMS', 'play'): 1, ('BAND DRUMS', 'allbeat'): 1, ('BAND DRUMS', 'nobeat'): 2,
    ('BAND DRUMS', 'idle'): 3, ('BAND DRUMS', 'half_time'): 4, ('BAND DRUMS', 'double_time'): 5,
    ('BAND BASS', 'play'): 10, ('BAND BASS', 'idle'): 11,
    ('BAND SINGER', 'play'): 20, ('BAND SINGER', 'idle'): 21,
    ('BAND KEYS', 'play'): 20, ('BAND KEYS', 'idle'): 21,  # in the singer's place
    ('PART GUITAR', 'play'): 30, ('PART GUITAR', 'idle'): 31,
    ('PART GUITAR', 'wail_on'): 32, ('PART GUITAR', 'wail_off'): 33,
    ('PART GUITAR', 'solo_on'): 34, ('PART GUITAR', 'solo_off'): 35,
    ('EVENTS', 'crowd_lighters_off'): 40, ('EVENTS', 'crowd_lighters_slow'): 41,
    ('EVENTS', 'crowd_lighters_fast'): 42, ('EVENTS', 'crowd_half_tempo'): 43,
    ('EVENTS', 'crowd_normal_tempo'): 44, ('EVENTS', 'crowd_double_tempo'): 45,
    ('EVENTS', 'lighting ()'): 50, ('EVENTS', 'lighting (flare)'): 51,
    ('EVENTS', 'lighting (blackout)'): 52, ('EVENTS', 'lighting (strobe)'): 53,
    ('EVENTS', 'lighting (color1)'): 54, ('EVENTS', 'lighting (color2)'): 55,
    ('EVENTS', 'lighting (chase)'): 56, ('EVENTS', 'lighting (sweep)'): 57,
    ('EVENTS', 'verse'): 60, ('EVENTS', 'chorus'): 61, ('EVENTS', 'solo'): 62,
    ('EVENTS', 'music_start'): 63, ('EVENTS', 'end'): 64,
    ('EVENTS', 'sync_head_bang'): 65, ('EVENTS', 'sync_wag'): 66, ('EVENTS', 'band_jump'): 67,
}

# TRIGGERS notes: next, previous and first light keyframe.
TRIGGER_NOTES = {48: 70, 49: 71, 50: 72}


class Rd:
    def __init__(self, b, p):
        self.b, self.p = b, p

    def u32(self):
        v, = struct.unpack_from('<I', self.b, self.p)
        self.p += 4
        return v

    def f(self, n=1):
        v = struct.unpack_from('<%df' % n, self.b, self.p)
        self.p += 4 * n
        return v if n > 1 else v[0]

    def u8(self):
        self.p += 1
        return self.b[self.p - 1]

    def s(self):
        n = self.u32()
        if n > 256:
            raise ValueError(f'bad string length {n} at {self.p}')
        self.p += n
        return self.b[self.p - n:self.p].decode('latin1')


def segment(scene, o):
    return bytes(scene['_stream'][o['stream_offset']:o['stream_offset'] + o['len']])


def bake_path(anim, base):
    """Sample a camera TransAnim into linear frames (base = first frame)."""
    end = milo_anim.anim_max_time(anim) or 0.0
    out = []
    m = base['m']
    offs = [list(m[0:3]), list(m[3:6]), list(m[6:9]), list(m[9:12])]
    for i in range(PATH_SAMPLES):
        pose = milo_anim.eval_transanim(anim, end * i / (PATH_SAMPLES - 1))
        cols = milo_anim._compose_cols(pose['pos'] or [0, 0, 0], pose['quat'] or [0, 0, 0, 1], [1, 1, 1])
        cols = milo_anim._mat_compose(cols, offs)
        fr = dict(base)
        fr['m'] = tuple(x for c in cols for x in c)
        fr['dur'], fr['ease'] = 0.0, 0.0
        fr['blend'] = end / (PATH_SAMPLES - 1) if i < PATH_SAMPLES - 1 else 0.0
        out.append(fr)
    return out


def parse_shot(scene, o, anims):
    b = segment(scene, o)
    p0 = o['frames'][0]['pose_offset']
    r = Rd(b, p0 - 20)
    count = r.u32()
    # RndAnimatable's unit: 0 = frames at 30 fps, 1 = 480 to a beat. The
    # looping byte behind the frames is 0 in every shot.
    beats = struct.unpack_from('<I', b, p0 - 24)[0]
    frames = []
    for _ in range(count):
        d = dict(dur=r.f(), blend=r.f(), ease=r.f(), fov=r.f(), m=r.f(12), off=r.f(2))
        r.f(3)
        d['targets'] = []
        for _t in range(r.u32()):
            r.u32()
            d['targets'].append((r.s(), r.s()))
        r.u32()
        d['parent'] = (r.s(), r.s())
        d['rot'] = r.u8()
        d['shake'] = r.f(4)
        frames.append(d)
    r.p += 5
    near = r.f()
    r.f()
    r.u8()
    r.f(2)
    path = r.s()
    r.u32()
    category = r.s()
    r.f()
    pairs = [(r.u32(), r.u32()) for _ in range(r.u32())]
    r.u32()
    hide = [r.s() for _ in range(r.u32())]
    crowd = r.s() if r.p + 4 <= len(b) else ''
    if path in anims:
        frames = bake_path(anims[path], frames[0])
        beats = 0  # the path has its own unit, 30 fps
    elif path:
        print(f'  note: {o["name"]}: camera path {path} missing', file=sys.stderr)
    assert 0.0 < near < 1000.0, (o['name'], near)
    return dict(frames=frames, beats=beats, category=category, pairs=pairs, hide=hide, crowd=crowd)


def collect_shots(v, venue, models):
    scene = milo_scene.parse_scene(f'{EXP}/world/{venue}/gen/{venue}.milo_ps2')
    anims = {o['name']: o for o in scene['objects'] if o['type'] == 'TransAnim'}
    shots = []
    for o in scene['objects']:
        if o['type'] != 'CamShot':
            continue
        s = parse_shot(scene, o, anims)
        if s['category'] not in CATEGORIES:
            continue
        odd = {f['parent'][0] for f in s['frames']} - set(OWNERS)
        if odd:
            print(f'  note: {venue}/{o["name"]} skipped: camera rides on {odd}', file=sys.stderr)
            continue
        props = o.get('props') or {}
        s['venue'], s['name'] = v, o['name']
        s['distance'] = DISTANCE[props.get('distance', 'null')]
        s['facing'] = FACING[props.get('facing', 'null')]
        s['solo'] = SOLO[props.get('solo', 'ok')]
        s['flags'] = sum(bit for k, bit, dflt in FLAGS if props.get(k, dflt))
        if 'start_guitarist0.way' in (props.get('bad_waypoints') or []):
            s['flags'] |= 256
        if s['beats']:
            s['flags'] |= 512
        s['hide_band'] = sum(1 << (OWNERS[h] - 1) for h in s['hide'] if h in OWNERS and h)
        s['hide'] = [h for h in s['hide'] if h.endswith('.mesh')]
        if s['crowd'] and s['crowd'] not in CROWD_SETS:
            raise ValueError(f'{venue} {o["name"]}: unknown crowd {s["crowd"]}')
        s['crowd'] = CROWD_SETS.get(s['crowd'], 0)
        shots.append(s)
    return shots


def collect_chars(venue):
    scene = milo_scene.parse_scene(f'{EXP}/world/{venue}/gen/{venue}_chars.milo_ps2')
    ways, crowds = {}, []
    for o in scene['objects']:
        if o['type'] == 'Waypoint':
            b = segment(scene, o)
            m = struct.unpack_from('<12f', b, 90)
            ways[o['name'].removesuffix('.way')] = m
        elif o['type'] == 'WorldCrowd':
            r = Rd(segment(scene, o), 29)
            r.s()
            r.u32()
            r.u8()
            chars = [(r.s(), r.f(3)) for _ in range(r.u32())]
            members = []
            for ci, (name, (height, _density, _radius)) in enumerate(chars):
                for k in range(r.u32()):
                    m = r.f(12)
                    yaw = math.atan2(-m[3], m[4])
                    members.append((MODELS.index(name), ci, k, m[9], m[10], m[11] - height * 0.5, yaw))
            crowds.append((CROWD_SETS[o['name']], members))
    marks = []
    for role, names in (('guitarist', ('start_guitarist0', 'walk_right')),
                        ('singer', ('start_singer', 'singer_start')),
                        ('bassist', ('start_bassist', 'bassist_start')),
                        ('drummer', ('start_drummer', 'drummer_start'))):
        m = next((ways[n] for n in names if n in ways), None)
        if m is None:
            raise ValueError(f'{venue}: no {role} mark')
        marks += [m[9], m[10], m[11], math.atan2(-m[3], m[4])]
    mp_marks = []
    for name in ('start_guitarist0mp', 'start_guitarist1mp'):
        m = ways[name]
        mp_marks += [m[9], m[10], m[11], math.atan2(-m[3], m[4])]
    return marks, mp_marks, crowds


def find_node(node, name):
    kids = node[1] if node[0] == 'parent' else None
    if not isinstance(kids, list):
        return None
    if kids and kids[0][1] == name:
        return kids
    for k in kids:
        hit = find_node(k, name)
        if hit is not None:
            return hit
    return None


def collect_director(venue):
    items = dtb.parse(open(f'{EXP}/world/{venue}/gen/{venue}.dtb', 'rb').read())
    root = ('parent', items)
    rows = {k[1][0][1]: (k[1][1][1], k[1][2][1]) for k in find_node(root, 'camera_durations')[1][1]}
    durations = [x for e in EXCITE for x in rows[e]]
    return durations, FACING[find_node(root, 'intro_camera_facing')[1][1]], \
        DISTANCE[find_node(root, 'intro_camera_distance')[1][1]]


def song_ids():
    text = open(f'{ROOT}/port/src/songs_meta.blood').read()
    block = re.search(r'IDS: \[str; \d+\] = \[(.*?)\]', text, re.S).group(1)
    return re.findall(r'"([^"]+)"', block)


def collect_song(sid):
    path = sorted(glob.glob(f'{EXP}/songs/{sid}/*.mid'))[0]
    data = open(path, 'rb').read()
    ntr = struct.unpack_from('>H', data, 10)[0]
    pos, tracks = 14, []
    for _ in range(ntr):
        ev, pos = build_data.parse_track(data, pos)
        tracks.append(ev)
    conv = build_data.ticks_to_ms_fn(tracks[0])
    sigs = sorted((t, x[2][0]) for t, *x in ((e[0], *e) for e in tracks[0] if e[1] == 'timesig'))
    events, frets, end = [], [], 0
    for ev in tracks:
        name = next((e[2] for e in ev if e[1] == 'name'), '')
        for e in ev:
            end = max(end, e[0])
            # Left-hand position: PART GUITAR notes 40..59 = frets 1..20.
            if name == 'PART GUITAR' and e[1] == 'on' and e[3] > 0 and 40 <= e[2] < 60:
                frets.append((round(conv(e[0])), e[2] - 39))
            if name == 'TRIGGERS' and e[1] == 'on' and e[3] > 0 and e[2] in TRIGGER_NOTES:
                events.append((round(conv(e[0])), TRIGGER_NOTES[e[2]]))
            if e[1] == 'text':
                code = TEXT_EVENTS.get((name, e[2].strip().strip('[]').strip()))
                if code:
                    events.append((round(conv(e[0])), code))
    events.sort()
    beats, tick, bar_start = [], 0, 0
    num = sigs[0][1] if sigs else 4
    si = 0
    while tick <= end + 480 * 8:
        while si < len(sigs) and sigs[si][0] <= tick:
            num, bar_start = sigs[si][1], sigs[si][0]
            si += 1
        beats.append((round(conv(tick)), ((tick - bar_start) // 480) % num == 0))
        tick += 480
    return beats, events, sorted(frets)


def fest_sky():
    """The festival's sky dome (fest.milo_ps2 `dome_sky.mesh`, parented to
    the camera) as coloured vertices: its texture is a plain gradient."""
    from PIL import Image
    import build_mesh_art
    base = os.path.join(ROOT, 'expanded', 'world', 'fest', 'gen')
    scene = milo_scene.parse_scene(os.path.join(base, 'fest.milo_ps2'))
    dome = next(o for o in scene['objects'] if o['type'] == 'Mesh' and o['name'] == 'dome_sky.mesh')
    mat = next(o for o in scene['objects'] if o['type'] == 'Mat' and o['name'] == dome['material'])
    tex = Image.open(os.path.join(ROOT, 'expanded', 'milo_textures', 'world', 'fest', 'gen', 'fest',
                                  'hemispherical_007.png')).convert('RGB').resize((32, 1), Image.BOX)
    verts, indices, _ = build_mesh_art._resolve_geom_source(dome, {dome['name']: dome})
    pos, col = [], []
    for v in verts:
        pos += [float(c) for c in v[:3]]
        r, g, b = tex.getpixel((min(31, max(0, int(float(v[10]) * 32))), 0))
        tint = mat['color_a_f32_17_32']
        col.append(0xff000000 | int(b * tint[2]) << 16 | int(g * tint[1]) << 8 | int(r * tint[0]))
    return pos, col, indices


def main():
    out = ['namespace stage_meta', '',
           '// Generated by tools/build_stage.py from the original venue scenes and',
           '// song MIDIs. Do not edit by hand. Layout: docs/stage_format.md.', '']

    def arr(name, typ, vals, fmt=str, per=16):
        out.append(f'pub const {name}: [{typ}; {len(vals)}] = [')
        for i in range(0, len(vals), per):
            out.append('    ' + ', '.join(fmt(x) for x in vals[i:i + per]) + ',')
        out.append(']')

    def fl(x):
        s = f'{x:.4f}'.rstrip('0')
        s = s + '0' if s.endswith('.') else s
        return '0.0' if s == '-0.0' else s

    shots, marks, mp, durations, intro = [], [], [], [], []
    crowd_start, crowd_count, crowd_venue, crowd_set, members = [], [], [], [], []
    shot_start = []
    for v, venue in enumerate(VENUES):
        shot_start.append(len(shots))
        shots += collect_shots(v, venue, MODELS)
        m, m2, crowds = collect_chars(venue)
        marks += m
        mp += m2
        for cs, mem in crowds:
            crowd_venue.append(v)
            crowd_set.append(cs)
            crowd_start.append(len(members))
            crowd_count.append(len(mem))
            members += mem
        d, fac, dist = collect_director(venue)
        durations += d
        intro += [fac, dist]
    shot_start.append(len(shots))
    for i, c in enumerate(CATEGORIES):
        out.append(f'pub const CAT_{c.upper()}: u32 = {i}u32')
    for k, bit, _ in FLAGS:
        out.append(f'pub const FLAG_{k.upper()}: u32 = {bit}u32')
    out.append('pub const FLAG_BAD_START: u32 = 256u32')
    out.append('pub const FLAG_BEATS: u32 = 512u32')
    sky_pos, sky_col, sky_idx = fest_sky()
    out.append('// The festival sky dome around the camera: x, y, z; colour; triangles.')
    arr('SKY_POS', 'f32', sky_pos, fl, 12)
    arr('SKY_COLOR', 'u32', sky_col, lambda x: f'{x}u32')
    arr('SKY_INDEX', 'u8', sky_idx, lambda x: f'{x}u8')
    out.append('// Band marks: guitarist, singer, bassist, drummer x (x, y, z, yaw).')
    arr('MARKS', 'f32', marks, fl, 8)
    out.append('// Two-player marks: player 1, player 2 x (x, y, z, yaw).')
    arr('MP_MARKS', 'f32', mp, fl, 8)
    out.append('// Bars per shot (lo, hi) for Boot, Bad, Okay, Great, Peak.')
    arr('CAMERA_DURATIONS', 'u8', durations, per=10)
    arr('INTRO_FACING_DISTANCE', 'u8', intro)
    out.append(f'pub const SHOT_COUNT: u64 = {len(shots)}u64')
    arr('SHOT_START', 'u16', shot_start)
    out.append(f'pub const SHOT_NAMES: [str; {len(shots)}] = [')
    out.extend(f'    "{VENUES[s["venue"]]}/{s["name"]}"' for s in shots)
    out.append(']')
    arr('SHOT_CATEGORY', 'u8', [CATEGORIES.index(s['category']) for s in shots])
    for key in ('distance', 'facing', 'solo', 'crowd', 'hide_band'):
        arr(f'SHOT_{key.upper()}', 'u8', [s[key] for s in shots])
    arr('SHOT_FLAGS', 'u16', [s['flags'] for s in shots])
    frames, fstart, pairs, pstart, hide, hstart, targets, tstart = [], [], [], [], [], [], [], []
    for s in shots:
        fstart.append(len(frames))
        pstart.append(len(pairs))
        hstart.append(len(hide))
        frames += s['frames']
        pairs += [c * 1000 + k for c, k in s['pairs']]
        hide += s['hide']
    fstart.append(len(frames))
    pstart.append(len(pairs))
    hstart.append(len(hide))
    for f in frames:
        tstart.append(len(targets))
        # An owner-less spot_neck target never resolves in the scene. A
        # waypoint target marks where the guitarist walks: use its root.
        targets += [OWNERS.get(o, 1) * 16 + BONES[b] for o, b in f['targets'] if o]
    tstart.append(len(targets))
    arr('FRAME_START', 'u16', fstart)
    arr('NEAR_START', 'u16', pstart)
    out.append('// Crowd members a shot shows as full 3D figures: model slot * 1000 + index.')
    arr('NEAR_MEMBERS', 'u16', pairs)
    arr('HIDE_START', 'u16', hstart)
    out.append(f'pub const HIDE_MESHES: [str; {len(hide)}] = [')
    out.extend(f'    "{h}"' for h in hide)
    out.append(']')
    out.append('// Camera frame: duration, blend (30 fps frames), ease, fov, eye xyz,')
    out.append('// forward xyz, up xyz, screen offset xy, shake freq/amp/max angles.')
    arr('FRAMES', 'f32', [x for f in frames for x in
                          (f['dur'], f['blend'], f['ease'], f['fov'], *f['m'][9:12], *f['m'][3:6],
                           *f['m'][6:9], *f['off'], *f['shake'])], fl, 19)
    arr('FRAME_PARENT', 'u8', [OWNERS[f['parent'][0]] * 16 + BONES[f['parent'][1]] if f['parent'][0] else 0
                               for f in frames])
    arr('TARGET_START', 'u16', tstart)
    out.append('// Target / parent code: owner (1 guitarist .. 4 drummer) * 16 + bone.')
    arr('TARGETS', 'u8', targets)
    out.append(f'pub const CROWD_MODELS: [str; {len(MODELS)}] = [')
    out.extend(f'    "{m}"' for m in MODELS)
    out.append(']')
    arr('CROWD_VENUE', 'u8', crowd_venue)
    arr('CROWD_SET', 'u8', crowd_set)
    arr('CROWD_START', 'u16', crowd_start)
    arr('CROWD_COUNT', 'u16', crowd_count)
    arr('MEMBER_MODEL', 'u8', [m[0] for m in members], per=32)
    out.append('// Slot of the model inside its crowd * 1000 + index within the model.')
    arr('MEMBER_KEY', 'u16', [m[1] * 1000 + m[2] for m in members])
    out.append('// Feet x, y, z and yaw.')
    arr('MEMBER_POS', 'f32', [x for m in members for x in m[3:7]], lambda x: f'{x:.2f}', 16)
    beats, bstart, evms, evcode, evstart = [], [], [], [], []
    frets, fstart = [], []
    tempos = []
    meta, _ = build_data.parse_meta()
    for sid in song_ids():
        b, e, fr = collect_song(sid)
        fstart.append(len(frets))
        last = 0
        for ms, fret in fr:
            if fret != last:
                frets.append(ms << 5 | fret)
                last = fret
        bstart.append(len(beats))
        prev = 0
        for ms, bar in b:
            d = ms - prev
            assert 0 <= d < 32768, (sid, ms, d)
            beats.append(d | (32768 if bar else 0))
            prev = ms
        evstart.append(len(evms))
        evms += [x[0] for x in e]
        evcode += [x[1] for x in e]
        tempos.append({'kTempoSlow': 0, 'kTempoMedium': 1, 'kTempoFast': 2}[meta[sid].get('anim_tempo', 'kTempoMedium')])
    bstart.append(len(beats))
    evstart.append(len(evms))
    fstart.append(len(frets))
    out.append('// Beat times per song: ms since the previous beat, bit 15 = downbeat.')
    arr('BEAT_START', 'u32', bstart)
    arr('BEAT_DELTA', 'u16', beats)
    out.append('// Song text events (codes: TEXT_EVENTS in tools/build_stage.py).')
    arr('EVENT_START', 'u32', evstart)
    arr('EVENT_MS', 'u32', evms)
    arr('EVENT_CODE', 'u8', evcode, per=32)
    out.append('// Fret-hand moves per song: ms << 5 | fret (1..20).')
    arr('FRET_START', 'u32', fstart)
    arr('FRET_MOVES', 'u32', frets)
    arr('SONG_ANIM_TEMPO', 'u8', tempos)
    path = f'{ROOT}/port/src/stage_meta.blood'
    with open(path, 'w') as f:
        f.write('\n'.join(out) + '\n')
    print(f'{path}: {len(shots)} shots, {len(frames)} frames, {len(members)} crowd members, '
          f'{len(beats)} beats, {len(evms)} events, {len(frets)} fret moves')


if __name__ == '__main__':
    main()
