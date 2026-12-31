#!/usr/bin/env python3
"""Build tutorial-mode data for the Blood port.

Decodes the original Training/Tutorials assets from the extracted disc
tree (`expanded/`, see tools/build_assets.sh):

* Script layer: `ui/gen/tutorials.dtb` (shared macros: WAIT_FOR_VO,
  START_BG_MUSIC, SHORT/LONG_VO_GAP, SONG_DELAY_SEC, END_OF_SONG_PERCENT,
  TUTORIAL_STATES chain, tut_script/tutorial_panel screens, tut_pause)
  and the 14 lesson scripts `ui/gen/tutorial_*.dtb`. For every script we
  extract, in document order: the `play_vo` keys (resolved against
  `tutorial/gen/tutorial_vo.dtb`), numeric task constants (GEMS_TO_HIT,
  HELD_NOTES_TO_HIT, ...), `switch_to_song` / `next_lesson` transitions
  and the matcher/player callback names that grade the task. The result
  is written to `docs/tutorial_lesson_map.md` (the committed mapping the
  Blood lesson state machine in `port/src/ui_tutorial.blood` implements).

* Chart layer: the 9 tutorial backing songs (tutorial102..206, listed in
  `config/gen/songs.dtb` like every other song) are appended to
  `charts.bin` AFTER the 64 regular songs (virtual chart indices 64..72).
  The regular 64 keep their committed `songs_meta.blood` order and blob
  bytes; only the header index count grows (index entries are inserted
  before the blob section, which shifts every blob offset by 9*12 bytes
  per difficulty set consistently -- readers use the header count).
  tutorial205/206.mid encode notes only in the easy pitch band; the
  original loads tutorials on Easy (`tut_loading_screen` sets
  kDifficultyEasy), and we replicate that single band to all four
  difficulty slots so the chart is never empty.

* Audio layer: backing stems `tutorialXXX_band.ogg` /
  `tutorialXXX_guitar.ogg` (guitar channels [2,3], vols/pans from
  songs.dtb) decoded with tools/vgs2wav exactly like build_audio.py;
  per-stream VO durations from the VGS headers (aligned with
  `sfx_meta.TUTORIAL_FILE` order) so the Blood VO queue can time
  WAIT_FOR_VO steps without host callbacks.

Committed products: this tool, `port/src/tutorial_meta.blood`,
`port/native/tutorial_vo_ids.h`, `port/web/tutorial_vo_ids.js` and
`docs/tutorial_lesson_map.md`. Generated OGGs/charts.bin are gitignored.

Usage: python3 tools/build_tutorial_data.py [--no-audio] [--force]
"""
import os
import re
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dtb as dtb_mod
from dtb import parse as dtb_parse
import build_data as bd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, 'expanded')
PORT = os.path.join(ROOT, 'port')
GEN = os.path.join(EXP, 'ui/gen')
TUT_SONGS = ['tutorial102', 'tutorial103', 'tutorial104', 'tutorial105',
             'tutorial202', 'tutorial203', 'tutorial204', 'tutorial205',
             'tutorial206']
FIRST_TUT_CHART = 64  # virtual chart-song index of TUT_SONGS[0]


def flatten(node, out=None):
    if out is None:
        out = []
    if node[0] == 'parent':
        for c in node[1]:
            flatten(c, out)
    else:
        out.append(node[1])
    return out


def vo_keys():
    items = dtb_parse(open(os.path.join(EXP, 'tutorial/gen/tutorial_vo.dtb'), 'rb').read())
    keys = []
    streams = {}
    for it in items:
        f = flatten(it)
        keys.append(f[0])
        streams[f[0]] = [s.lower() for s in f[1:]]
    return keys, streams


def script_flats(path):
    items = dtb_parse(open(path, 'rb').read())
    return [flatten(it) for it in items]


# tut_script milo views whose set_frame/animate events the lesson
# scripts drive for the intro demo animations (t1_demo_* are the
# MatAnims on the t1_guitar panels; t2_whammy_* the whammy demo).
DEMO_VIEWS = ('t3_hopo_anim.view', 't1_guitar.view', 't1_demo_1.mnm',
              't1_demo_2.mnm', 't1_demo_3.mnm', 't2_whammy_wrong.mnm',
              't2_whammy_right.mnm', 't2_wail.tnm', 't2_whammy.view')


def parse_script(path, known_vo):
    """Extract VO keys (in order), numeric constants, transitions,
    callback names and intro highlight/demo-frame events from one
    lesson .dtb script."""
    items = dtb_parse(open(path, 'rb').read())
    vos, consts, transitions, callbacks, events = [], {}, [], [], []
    flats = [flatten(it) for it in items]
    cur_vo = '-'
    for fi, f in enumerate(flats):
        if not f:
            continue
        # A bare ('NAME') item followed by a bare value item is one
        # constant definition in this DTB encoding (e.g. GEMS_TO_HIT, 6).
        if len(f) == 1 and isinstance(f[0], str) and re.fullmatch(r'[A-Z][A-Z0-9_]+', f[0]) \
                and fi + 1 < len(flats) and flats[fi + 1] \
                and all(isinstance(x, (int, float)) for x in flats[fi + 1]):
            vals = flats[fi + 1]
            consts[f[0]] = vals[0] if len(vals) == 1 else vals
        # play_vo <keys...>: keep only tokens that are real VO keys
        # (skips the if_else/cond scaffolding around done/timeout keys).
        for i, tok in enumerate(f):
            if tok == 'play_vo':
                for t in f[i + 1:]:
                    if t in known_vo:
                        vos.append(t)
                        cur_vo = t
        # Intro highlight/demo events, attributed to the VO line they
        # play under (the last play_vo seen): `*_highlight.view`
        # set_showing TRUE, and set_frame/animate on the demo views.
        for i, tok in enumerate(f):
            if isinstance(tok, str) and tok.endswith('_highlight.view') \
                    and 'set_showing' in f and 'TRUE' in f:
                ev = (cur_vo, tok)
                if not events or events[-1] != ev:
                    events.append(ev)
            if tok in DEMO_VIEWS and 'set_frame' in f:
                j = f.index('set_frame')
                if j + 1 < len(f):
                    ev = (cur_vo, f'{tok} set_frame {f[j + 1]}')
                    if not events or events[-1] != ev:
                        events.append(ev)
            if tok in DEMO_VIEWS and 'animate' in f:
                ev = (cur_vo, f'{tok} animate')
                if not events or events[-1] != ev:
                    events.append(ev)
        # Numeric task constants: ('NAME', value...) top-level items.
        if isinstance(f[0], str) and re.fullmatch(r'[A-Z][A-Z0-9_]+', f[0]) and len(f) >= 2 \
                and all(isinstance(x, (int, float)) for x in f[1:]):
            consts[f[0]] = f[1] if len(f) == 2 else f[1:]
        for i, tok in enumerate(f):
            if tok in ('switch_to_song', 'next_lesson') and i + 2 < len(f):
                transitions.append((tok, f[i + 1], f[i + 2] if tok == 'switch_to_song' else None))
        if f[0] == 'new' and len(f) > 3 and 'callback' in str(f[3]):
            cbs = [t for t in f if isinstance(t, str) and t.endswith('_callback')]
            callbacks.append((f[2], cbs))
    return {'vo': vos, 'consts': consts, 'transitions': transitions,
            'callbacks': callbacks, 'events': events}


def gate_thresholds(flats):
    """tutorials.dtb tutorials_panel gating: tut_2.btn enabled when
    campaign.tutorials_done >= N1, tut_3.btn when >= N2 (the panel's
    `do done campaign tutorials_done` then `>= done N` tests)."""
    out = {}
    for f in flats:
        for i, tok in enumerate(f):
            if tok == '>=' and i + 2 < len(f) and f[i + 1] == 'done' \
                    and isinstance(f[i + 2], (int, float)):
                # The button whose set_state this if_else belongs to is
                # the nearest preceding tut_N.btn token.
                for j in range(i - 1, -1, -1):
                    if f[j] == 'tut_2.btn':
                        out.setdefault('group2', int(f[i + 2]))
                        break
                    if f[j] == 'tut_3.btn':
                        out.setdefault('group3', int(f[i + 2]))
                        break
    return out


def wail_deploy_rate(flats):
    """tutorial_24's set_star_power_deploy_rate value (0.01)."""
    for f in flats:
        for i, tok in enumerate(f):
            if tok == 'set_star_power_deploy_rate' and i + 1 < len(f) \
                    and isinstance(f[i + 1], (int, float)):
                return float(f[i + 1])
    return None


# UI lesson (group, idx) -> script state, in original chain order. The
# port's training screen lists these 14 lessons; each maps to exactly
# one tutorial_*.dtb script (group 2's first two UI lessons are the two
# halves of tutorial_31: string_basics VO part, then the HOPO trainer).
LESSONS = [
    # group, idx, state, script, kind, chart song, target const
    (0, 0, 'intro', 'tutorial_11_tuning.dtb', 'tuning', 'tutorial102', None),
    (0, 1, 'playing_notes', 'tutorial_12_playing_notes.dtb', 'notes', 'tutorial102', 'GEMS_TO_HIT'),
    (0, 2, 'diff_notes', 'tutorial_13_diff_notes.dtb', 'diff_notes', 'tutorial103', 'DIFF_NOTES_TO_HIT'),
    (0, 3, 'held_notes', 'tutorial_14_held_notes.dtb', 'sustains', 'tutorial104', 'HELD_NOTES_TO_HIT'),
    (0, 4, 'chords', 'tutorial_15_chords.dtb', 'chords', 'tutorial105', 'CHORDS_TO_HIT'),
    (0, 5, 'interface', 'tutorial_16_interface.dtb', 'interface', 'tutorial105', None),
    (1, 0, 'star_intro', 'tutorial_21_star_intro.dtb', 'intro_only', 'tutorial202', None),
    (1, 1, 'star_combos', 'tutorial_22_star_combos.dtb', 'star_phrase', 'tutorial202', None),
    (1, 2, 'whammy', 'tutorial_23_whammy.dtb', 'whammy', 'tutorial203', None),
    (1, 3, 'wail', 'tutorial_24_wail.dtb', 'wail', 'tutorial204', 'STAR_GEMS_TO_HIT'),
    (2, 0, 'freestyle', 'tutorial_31_freestyle.dtb', 'intro_only', 'tutorial205', None),
    (2, 1, 'freestyle', 'tutorial_31_freestyle.dtb', 'hopo_trainer', 'tutorial205', 'HOPOS_TO_HIT'),
    (2, 2, 'sustain', 'tutorial_32_sustain.dtb', 'hopo_real', 'tutorial205', 'HOPOS_TO_HIT'),
    (2, 3, 'pulloff', 'tutorial_33_pulloff.dtb', 'pulloff', 'tutorial206', 'PULLOFFS_TO_HIT'),
]


def songs_meta_ids():
    src = open(os.path.join(PORT, 'src/songs_meta.blood')).read()
    m = re.search(r'pub const IDS: \[str; \d+\] = \[(.*?)\]', src, re.S)
    ids = re.findall(r'"([^"]+)"', m.group(1))
    assert len(ids) == 64, f'expected 64 regular songs, got {len(ids)}'
    return ids


def parse_tutorial_midi(path):
    parsed = bd.parse_midi(path)
    if parsed is None:
        return [([], []) for _ in range(4)], [], []
    diffs, big_notes, sections = parsed
    # tutorial205/206 encode only the easy band; replicate it (the
    # original loads tutorials on Easy) so no difficulty slot is empty.
    if diffs[0][0] and all(not d[0] for d in diffs[1:]):
        diffs = [diffs[0]] * 4
    return diffs, big_notes, sections


def build_charts(meta_ids, songs):
    """Return (charts_bin_bytes, {sid: (easy_notes, easy_sp)})."""
    order = meta_ids + TUT_SONGS
    blob = bytearray()
    index = []
    counts = {}
    for sid in order:
        if sid in TUT_SONGS:
            diffs, big_notes, sections = parse_tutorial_midi(os.path.join(EXP, 'tutorial', sid + '.mid'))
        else:
            v = songs[sid]
            parsed = bd.parse_midi(os.path.join(EXP, v['song']['midi_file']))
            if parsed is None:
                diffs, big_notes, sections = [([], []) for _ in range(4)], [], []
            else:
                diffs, big_notes, sections = parsed
        counts[sid] = (len(diffs[0][0]), len(diffs[0][1]))
        for notes, sps in diffs:
            off = len(blob)
            for sm, em, lane, flags, tt in notes:
                blob += struct.pack('<IIBBHHH', sm, em, lane, flags, tt, 0, 0)
            blob += struct.pack('<I', len(sps))
            for sm, em in sps:
                blob += struct.pack('<II', sm, em)
            # Trailing per-diff blocks (goal-practicepitch): big-note
            # markers + EVENTS section starts (empty for tutorials).
            blob += struct.pack('<I', len(big_notes))
            for tick, ms, lo, hi in big_notes:
                blob += struct.pack('<IIII', tick, ms, lo, hi)
            blob += struct.pack('<I', len(sections))
            for ms in sections:
                blob += struct.pack('<I', ms)
            index.append((off, len(notes), len(sps)))
    out = bytearray()
    out += b'GHCH' + struct.pack('<III', 1, len(order), len(index))
    for off, nn, ns in index:
        out += struct.pack('<III', off, nn, ns)
    out += blob
    return bytes(out), counts


def ensure_vgs2wav():
    exe = os.path.join(ROOT, 'tools/vgs2wav')
    if not os.path.exists(exe):
        src = os.path.join(ROOT, 'tools/vgs2wav.c')
        r = subprocess.run(['cc', '-O2', '-o', exe, src], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'cc vgs2wav.c failed: {r.stderr}')
    return exe


def decode_stems(sid, song_fields, force):
    out = os.path.join(PORT, 'web/data/audio')
    os.makedirs(out, exist_ok=True)
    band = os.path.join(out, sid + '_band.ogg')
    gtr = os.path.join(out, sid + '_guitar.ogg')
    if not force and os.path.exists(band) and os.path.exists(gtr) \
            and os.path.getsize(band) > 1000 and os.path.getsize(gtr) > 1000:
        return sid + ' cached'
    vgs = ensure_vgs2wav()
    src = os.path.join(EXP, 'tutorial', sid + '.vgs')
    s = song_fields['song']
    guitar = ','.join(str(x) for x in s['tracks']['guitar'])
    vols = ','.join(str(x) for x in s['vols'])
    pans = ','.join(str(x) for x in s['pans'])
    tmpdir = os.path.join(ROOT, 'tmp')
    os.makedirs(tmpdir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmpdir) as td:
        bw, gw = os.path.join(td, 'b.wav'), os.path.join(td, 'g.wav')
        r = subprocess.run([vgs, src, bw, gw, '--guitar', guitar, '--vols', vols, '--pans', pans],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'{sid}: vgs2wav failed: {r.stderr}')
        for wav, ogg in ((bw, band), (gw, gtr)):
            r = subprocess.run(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-i', wav,
                                '-c:a', 'libvorbis', '-q:a', '4', '-ar', '44100', '-ac', '2', ogg],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if r.returncode != 0:
                r = subprocess.run(['oggenc', '-Q', '-q', '4', '-o', ogg, wav],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if r.returncode != 0:
                raise RuntimeError(f'{sid}: vorbis encode failed: {r.stderr}')
    return sid + ' ok'


def tutorial_file_order():
    """Stream id order of sfx_meta.TUTORIAL_FILE (the VO_STREAM index
    space) parsed from the committed generated meta."""
    src = open(os.path.join(PORT, 'src/sfx_meta.blood')).read()
    m = re.search(r'pub const TUTORIAL_FILE: \[str; \d+\] = \[(.*?)\]', src, re.S)
    files = re.findall(r'"([^"]+)"', m.group(1))
    return [os.path.basename(f)[:-4] for f in files]  # strip .ogg


def vo_durations_ms(order):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from build_sfx_assets import vgs_header
    eng = os.path.join(EXP, 'tutorial/streams/eng')
    durs = []
    for sid in order:
        p = os.path.join(eng, sid + '.vgs')
        if not os.path.exists(p):
            durs.append(0)
            continue
        _chs, dur = vgs_header(p)
        durs.append(int(round(dur * 1000.0)))
    return durs


def write_meta(order, durs, counts, gates, wail_rate):
    lines = [
        '// Generated by tools/build_tutorial_data.py -- do not edit by hand.',
        '// Tutorial chart/backing tables appended after the 64 regular songs',
        '// in charts.bin, plus per-stream tutorial VO durations aligned with',
        '// gh.sfx_meta.TUTORIAL_FILE order (VO_STREAM index space).',
        'namespace gh.tutorial_meta',
        '',
        f'pub const FIRST_TUT_CHART: u32 = {FIRST_TUT_CHART}u32',
        f'pub const TUT_SONG_COUNT: u64 = {len(TUT_SONGS)}u64',
        'pub const TUT_BACKING_IDS: [str; 9] = [',
    ]
    for sid in TUT_SONGS:
        lines.append(f'    "{sid}",')
    lines.append(']')
    lines.append('pub const TUT_CHART_NOTES: [u32; 9] = [' + ', '.join(f'{counts[s][0]}u32' for s in TUT_SONGS) + ']')
    lines.append('pub const TUT_CHART_SP: [u32; 9] = [' + ', '.join(f'{counts[s][1]}u32' for s in TUT_SONGS) + ']')
    lines.append('')
    lines.append('// tutorials.dtb tutorials_panel group gating: tut_2.btn is')
    lines.append('// kNormal when campaign.tutorials_done >= TUT_GROUP2_DONE_MIN')
    lines.append('// (else kDisabled), tut_3.btn likewise at TUT_GROUP3_DONE_MIN.')
    lines.append(f'pub const TUT_GROUP2_DONE_MIN: u32 = {gates["group2"]}u32')
    lines.append(f'pub const TUT_GROUP3_DONE_MIN: u32 = {gates["group3"]}u32')
    lines.append('// tutorial_24_wail sets star_power_deploy_rate 0.01 (scoring.dtb')
    lines.append('// normal rate is 0.125 of the meter per beat).')
    lines.append(f'pub const WAIL_DEPLOY_RATE_MILLI: u32 = {int(round(wail_rate * 1000))}u32')
    lines.append(f'pub const WAIL_DEPLOY_RATE: f32 = {wail_rate}')
    lines.append('')
    lines.append(f'pub const TUT_VO_DUR_MS: [u32; {len(order)}] = [')
    for i in range(0, len(durs), 8):
        lines.append('    ' + ', '.join(f'{d}u32' for d in durs[i:i + 8]) + ',')
    lines.append(']')
    lines.append('')
    lines.append('''/// Backing-chart index 0..8 for a tutorial backing id, or -1.
pub fn backing_index_of(id: str) -> i32 {
    let i = 0u64
    while i < TUT_SONG_COUNT {
        if TUT_BACKING_IDS[i] == id { return i.to_i32() }
        i += 1u64
    }
    -1i32
}

/// Virtual charts.bin song index (64+s) for backing slot s, or -1.
pub fn chart_index_of_backing(slot: u32) -> i32 {
    if slot.to_u64() >= TUT_SONG_COUNT { return -1i32 }
    (FIRST_TUT_CHART + slot).to_i32()
}

/// Estimated VO duration (ms) for a TUTORIAL_FILE stream index.
pub fn vo_dur_ms(stream: u32) -> u32 {
    if stream.to_u64() >= TUT_VO_DUR_MS.len() { return 0u32 }
    TUT_VO_DUR_MS[stream.to_u64()]
}''')
    open(os.path.join(PORT, 'src/tutorial_meta.blood'), 'w').write('\n'.join(lines) + '\n')
    # Native host table (dynamic tutorial-VO SFX ids 300+stream).
    h = ['// Generated by tools/build_tutorial_data.py -- do not edit by hand.',
         '// Tutorial VO stream ids in sfx_meta.TUTORIAL_FILE order.',
         '#ifndef GH2_TUTORIAL_VO_IDS_H', '#define GH2_TUTORIAL_VO_IDS_H',
         f'static const char *TUT_VO_IDS[{len(order)}] = {{']
    for i in range(0, len(order), 4):
        h.append('    ' + ' '.join(f'"{s}",' for s in order[i:i + 4]))
    h.append('};')
    h.append('#endif')
    open(os.path.join(PORT, 'native/tutorial_vo_ids.h'), 'w').write('\n'.join(h) + '\n')
    # Web host table.
    js = ['// Generated by tools/build_tutorial_data.py -- do not edit by hand.',
          '// Tutorial VO stream ids in sfx_meta.TUTORIAL_FILE order.',
          'export const TUT_VO_IDS = [']
    for i in range(0, len(order), 6):
        js.append('  ' + ', '.join(f"'{s}'" for s in order[i:i + 6]) + ',')
    js.append('];')
    open(os.path.join(PORT, 'web/tutorial_vo_ids.js'), 'w').write('\n'.join(js) + '\n')


def write_doc(scripts, counts, durs_by_id, gates, wail_rate):
    lines = [
        '# Tutorial (Training) lesson map',
        '',
        'Generated by `tools/build_tutorial_data.py` from the original',
        '`expanded/ui/gen/tutorials.dtb` + `tutorial_*.dtb` scripts,',
        '`tutorial/gen/tutorial_vo.dtb`, the tutorial song MIDIs in',
        '`config/gen/songs.dtb` and the tutorial VO streams. Do not edit',
        'by hand; rerun the builder after changing sources. The Blood',
        'state machine implementing this map is `port/src/ui_tutorial.blood`.',
        '',
        'Shared macros (`tutorials.dtb`): `WAIT_FOR_VO` waits while',
        '`tutorial.is_vo_playing`; `START_BG_MUSIC` sleeps 0.01s then 1s',
        'and plays the `bkgd_music` bank loop; `SHORT_VO_GAP` = 0.5s,',
        '`LONG_VO_GAP` = 0.6s; `SONG_DELAY_SEC` = 3.2s of song before the',
        'intro pause; `END_OF_SONG_PERCENT` = 97 (a task fails when the',
        'song passes 97% complete, `lesson_running`); trainer tasks',
        '(`wait_timeout ... 60`) time out after 60s. Groups chain through',
        '`TUTORIAL_STATES` = intro, playing_notes, diff_notes, held_notes,',
        'chords, interface, wrapup, star_intro, star_combos, whammy, wail,',
        'freestyle, sustain, pulloff; `switch_to_song` loads the next',
        'backing track, `next_lesson` continues on the loaded song.',
        '',
        f"Group gating (`tutorials.dtb` tutorials_panel): `tut_2.btn` is",
        f"disabled until `campaign.tutorials_done >= {gates['group2']}` and",
        f"`tut_3.btn` until `>= {gates['group3']}` (completed tutorial",
        'groups; the wrapup scripts increment the counter as a group',
        'finishes). The port derives the same counter from its',
        'per-lesson done bitmask (all lessons of a group done).',
        '',
        f"Wail deploy rate (`tutorial_24_wail.dtb`): {wail_rate} of the",
        'star-power meter per beat (normal `scoring.star_power.deploy_rate`',
        'is 0.125), set by `player0.set_star_power_deploy_rate` before the',
        '8-star-gem task; a full meter therefore burns for ~100 beats.',
        '',
        '| group/lesson | state | script | kind | backing (chart idx, easy notes/SP) | target | transitions |',
        '|---|---|---|---|---|---|---|',
    ]
    for (g, idx, state, script, kind, song, target) in LESSONS:
        slot = TUT_SONGS.index(song)
        info = scripts[script]
        t = target or '-'
        if target and target in info['consts']:
            t = f"{target}={info['consts'][target]}"
        trans = ', '.join(f"{a} {b}" + (f' {c}' if c else '') for a, b, c in info['transitions']) or '-'
        lines.append(f"| {g}/{idx} | `{state}` | `{script}` | {kind} | `{song}` ({FIRST_TUT_CHART + slot}, {counts[song][0]}/{counts[song][1]}) | {t} | {trans} |")
    lines += ['', '## Per-script extraction', '']
    for _g, _i, _s, script, _k, _song, _t in LESSONS:
        pass
    seen = []
    for row in LESSONS:
        if row[3] in seen:
            continue
        seen.append(row[3])
        info = scripts[row[3]]
        lines.append(f"### `{row[3]}`")
        lines.append('')
        lines.append(f"- VO keys in order: {', '.join('`' + v + '`' for v in info['vo'])}")
        if info['consts']:
            lines.append(f"- Numeric constants: {', '.join(f'`{k}={v}`' for k, v in info['consts'].items())}")
        for name, cbs in info['callbacks']:
            lines.append(f"- callback object `{name}`: {', '.join('`' + c + '`' for c in cbs)}")
        if info['events']:
            lines.append('- intro highlight/demo events (VO line: view):')
            for vo, ev in info['events']:
                lines.append(f"  - `{vo}`: `{ev}`")
        lines.append('')
    lines += [
        '## Feedback VO banks (`tutorial_vo.dtb`)',
        '',
        '`hit_vo`/`great_hit_vo`/`near_miss_vo`/`timeout_vo` rotate through',
        'their stream groups (vgood*, vgreat*, vmiss*, vtimeout*); the',
        'per-lesson callbacks above choose which bank a hit/miss/release',
        'plays. `tuning_hit_vo` rotates v10106..v10110 per tuned fret.',
        'Placeholder streams (`placeholder_bleep`: diff_notes_4, chords_3/4,',
        'wail_no_wail_2, wail_no_star) and the missing vgreat13.vgs stay',
        'silent (duration 0 / no file).',
        '',
        '## VO durations (ms, eng streams)',
        '',
        '| stream | ms |',
        '|---|---|',
    ]
    for sid in sorted(durs_by_id):
        lines.append(f'| `{sid}` | {durs_by_id[sid]} |')
    lines.append('')
    open(os.path.join(ROOT, 'docs/tutorial_lesson_map.md'), 'w').write('\n'.join(lines) + '\n')


def main():
    no_audio = '--no-audio' in sys.argv
    force = '--force' in sys.argv
    songs, _venues = bd.parse_meta()
    meta_ids = songs_meta_ids()
    for sid in TUT_SONGS:
        assert sid in songs, f'{sid} missing from songs.dtb'
    known_vo, _streams = vo_keys()
    scripts = {}
    for row in LESSONS:
        if row[3] not in scripts:
            scripts[row[3]] = parse_script(os.path.join(GEN, row[3]), set(known_vo))
    shared = parse_script(os.path.join(GEN, 'tutorials.dtb'), set(known_vo))
    print('shared consts:', {k: shared['consts'][k] for k in
          ('SONG_DELAY_SEC', 'END_OF_SONG_PERCENT') if k in shared['consts']})
    gates = gate_thresholds(script_flats(os.path.join(GEN, 'tutorials.dtb')))
    assert gates.get('group2') is not None and gates.get('group3') is not None, \
        f'tutorials.dtb: group gate thresholds not found: {gates}'
    wail_rate = wail_deploy_rate(script_flats(os.path.join(GEN, 'tutorial_24_wail.dtb')))
    assert wail_rate is not None, 'tutorial_24_wail.dtb: deploy rate not found'
    print('group gates (tutorials_done >=):', gates, '| wail deploy rate:', wail_rate)
    # Validate every lesson target constant exists in its script.
    for (g, idx, state, script, kind, song, target) in LESSONS:
        if target:
            assert target in scripts[script]['consts'], f'{script}: missing {target}'
    charts, counts = build_charts(meta_ids, songs)
    for dest in (os.path.join(PORT, 'assets/charts.bin'), os.path.join(PORT, 'web/data/charts.bin')):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        open(dest, 'wb').write(charts)
    print(f'wrote charts.bin ({len(charts)} bytes, {len(meta_ids) + len(TUT_SONGS)} songs)')
    for sid in TUT_SONGS:
        print(' ', sid, counts[sid])
    if not no_audio:
        for sid in TUT_SONGS:
            print(decode_stems(sid, songs[sid], force), flush=True)
    order = tutorial_file_order()
    durs = vo_durations_ms(order)
    write_meta(order, durs, counts, gates, wail_rate)
    print(f'wrote tutorial_meta.blood + host VO tables ({len(order)} streams)')
    write_doc(scripts, counts, dict(zip(order, durs)), gates, wail_rate)
    print('wrote docs/tutorial_lesson_map.md')


if __name__ == '__main__':
    main()
