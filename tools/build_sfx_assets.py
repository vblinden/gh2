#!/usr/bin/env python3
"""Decode original GH2 non-song audio (bank SFX, crowd/menu streams,
tutorial voice) to OGG Vorbis under port/web/data/sfx/ and regenerate
port/src/sfx_meta.blood + docs/sfx_audio_manifest.md.

Sources (from the extracted PS2 disc tree, `expanded/`):
  * SynthSample objects embedded in the Milo sound banks
    (sfx/gen/{ingame,metagame,practice,song_default}_bank.milo_ps2 and
    tutorial/gen/tutorial_bank.milo_ps2, named by config/gen/sound.dtb),
    plus the eight per-venue world banks
    (world/<venue>/gen/<venue>_bank.milo_ps2, named by each venue dtb
    `sound.bank`): crowd reaction one-shots (crowd_upto_*/crowd_dnto_*,
    crowd_begin/win/lose), claps, blewbignote variants and song_lose1.
    Venue-bank cue ids are prefixed `<venue>_` in sfx_meta (samples keep
    their on-disc stems, which are already venue-versioned except the
    byte-identical song_lose1 / fest+stone crowd_v5_* shared stems).
    Each sample is mono PS-ADPCM (16-byte VAG-style frames, byte 1 == 2
    ignored) at its header rate (mostly 22050 Hz). These carry every
    UI/menu cue (button_*), gameplay cue (miss_*, sp_*, streak_*,
    track_*) and the bank crowd/meter loops (slider_crowd1, flush,
    postshow_loop*, meta_crowdlp1, meta_people*).
  * VGS streams decoded with tools/vgs2wav (all channels mixed to the
    band stem): world/<venue>/streams crowd loops per rock-meter state
    plus encore intro/outro (and stone's wingame), sfx/streams menu
    metaloops + credits, tutorial/tutorial*.vgs backing tracks, and
    tutorial/streams/<lang>/*.vgs voice lines (1 channel, 22050 Hz).

Usage:
  python3 tools/build_sfx_assets.py [--expanded DIR] [--force]
      [--all-tutorial | --tutorial-lang eng,deu | --no-tutorial]
      [--limit N | --tutorial-limit N] [--no-streams] [--no-backing]
      [--jobs N] [--meta-only] [--no-meta]

Defaults decode the bank samples, one-sample cue aliases, all
sfx/world streams, the tutorial backing tracks and the English
tutorial voice set (125 files). --all-tutorial additionally decodes
deu/esl/fre/ita (625 voice files total). Generated OGGs are NOT
committed (port/web/data/ is gitignored); the committed products are
this tool, port/src/sfx_meta.blood and docs/sfx_audio_manifest.md.
The metadata/manifest always describe the full predictable output
set regardless of --limit/--no-* decode subsets.
"""
import argparse
import collections
import hashlib
import os
import re
import struct
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dtb import parse as dtb_parse  # noqa: E402
from milo_ps2 import parse_container, parse_root_dir, split_segments  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = os.path.join(ROOT, 'port')
OUT_DEFAULT = os.path.join(PORT, 'web/data/sfx')
META_PATH = os.path.join(PORT, 'src/sfx_meta.blood')
MANIFEST_PATH = os.path.join(ROOT, 'docs/sfx_audio_manifest.md')
TMPROOT = os.path.join(ROOT, 'tmp')

# Bank priority for choosing the canonical copy of a duplicated sample
# (tutorial-bank copies are re-quantised ADPCM of the same audio for a
# handful of stems; ingame/metagame are preferred).
BANK_SOURCES = [
    ('ingame', 'sfx/gen/ingame_bank.milo_ps2'),
    ('metagame', 'sfx/gen/metagame_bank.milo_ps2'),
    ('practice', 'sfx/gen/practice_bank.milo_ps2'),
    ('song_default', 'sfx/gen/song_default_bank.milo_ps2'),
    ('tutorial', 'tutorial/gen/tutorial_bank.milo_ps2'),
]
# Per-venue world banks (world/<venue>/gen/<venue>.dtb `sound.bank`),
# appended after the config banks so priority dedupe keeps the config
# copies; their sample stems are venue-versioned (clap_v1_1,
# blewbignote_v8_3, crowd_s2_upto_good1, ...) except song_lose1 and the
# fest/stone-shared crowd_v5_* stems, which are byte-identical across
# the venues that carry them (verified by hash in the manifest).
VENUE_BANK_SOURCES = [
    (v, f'world/{v}/gen/{v}_bank.milo_ps2') for v in
    ['battle', 'small1', 'small2', 'big', 'theatre', 'fest', 'arena', 'stone']
]
BANK_SOURCES = BANK_SOURCES + VENUE_BANK_SOURCES
# songs_meta.blood VENUES order.
VENUES = ['battle', 'small1', 'small2', 'big', 'theatre', 'fest', 'arena', 'stone']
CROWD_STATE_ORDER = ['intro', 'danger', 'poor', 'norm', 'good',
                     'encore_intro', 'encore_outro', 'win']
EXCITEMENT_STATE = {  # venue-dtb excitement token -> crowd file state
    'kExcitementBoot': 'danger',
    'kExcitementBad': 'poor',
    'kExcitementOkay': 'norm',
    'kExcitementGreat': 'good',
    'kExcitementPeak': 'good',
}
COEF_POS = [0, 60, 115, 98, 122]
COEF_NEG = [0, 0, -52, -55, -60]


# ---------------------------------------------------------------------------
def find_expanded(arg):
    cands = []
    if arg:
        cands.append(arg)
    if os.environ.get('GH2_EXPANDED'):
        cands.append(os.environ['GH2_EXPANDED'])
    cands.append(os.path.join(ROOT, 'expanded'))
    d = ROOT
    for _ in range(5):
        d = os.path.dirname(d)
        cands.append(os.path.join(d, 'expanded'))
    for c in cands:
        if c and os.path.isfile(os.path.join(c, 'sfx/gen/ingame_bank.milo_ps2')):
            return os.path.abspath(c)
    sys.exit('cannot find expanded/ (PS2 disc tree): pass --expanded DIR or '
             'set GH2_EXPANDED (looked in: %s)' % ', '.join(cands))


def read_str(buf, off):
    n = struct.unpack_from('<I', buf, off)[0]
    return buf[off + 4:off + 4 + n].decode('latin1'), off + 4 + n


def stem_of(name):
    return name[:-4] if name.endswith('.wav') else name


def cue_id_of(name):
    return name[:-4] if name.endswith('.cue') else stem_of(name)


# ---------------------------------------------------------------------------
# Milo bank parsing. Segment layout verified against all five banks:
#   SynthSample rev5: ... u32 len + "../samples/<src>.wav", then packed:
#     u8 loop, i32 loop_start, i32 loop_end(-1 if none), i32 11, i32 2,
#     i32 sample_count, i32 rate, i32 adpcm_bytes, u8 1, ADPCM frames.
#   Sfx rev4: u32 0, u32 0, u8 0, u32 layer_count, per layer:
#     str sample_name, 52 bytes (f32 vol?, f32 pan, f32 ?, ...)
#   SfxSeq rev3: u32 1, 20 zero bytes, f32 delay, str target cue.
#   RandomGroupSeq rev1: 36 bytes header, u32 count, str[count], u32 1.
def parse_sample(seg, entry_name):
    idx = seg.find(b'samples/')
    if idx < 0:
        raise ValueError(f'{entry_name}: SynthSample without samples path')
    path = after = None
    for start in range(max(4, idx - 16), idx + 1):
        n = struct.unpack_from('<I', seg, start - 4)[0]
        cand = seg[start:start + n]
        if n > 0 and start + n <= len(seg) and b'samples/' in cand \
                and cand.endswith(b'.wav'):
            path, after = cand.decode('latin1'), start + n
            break
    if path is None:
        raise ValueError(f'{entry_name}: bad SynthSample path string')
    rest = seg[after:]
    if len(rest) < 30:
        raise ValueError(f'{entry_name}: truncated SynthSample header')
    f = [struct.unpack_from('<i', rest, 1 + 4 * k)[0] for k in range(7)]
    loop, lstart, lend, f2, f3, nsamp, rate, nbytes = (
        rest[0], f[0], f[1], f[2], f[3], f[4], f[5], f[6])
    if f2 != 11 or f3 != 2 or rest[29] != 1:
        raise ValueError(f'{entry_name}: unexpected SynthSample fields {f} '
                         f'byte29={rest[29]}')
    if rate not in (8000, 11025, 12000, 16000, 22050, 32000, 44100) \
            or nsamp <= 0 or nbytes % 16 or len(rest) - 30 != nbytes \
            or nsamp > (nbytes // 16) * 28:
        raise ValueError(f'{entry_name}: implausible SynthSample header '
                         f'rate={rate} samples={nsamp} bytes={nbytes} '
                         f'rest={len(rest)}')
    return dict(path=path, loop=loop, loop_start=lstart, loop_end=lend,
                rate=rate, samples=nsamp, adpcm=rest[30:30 + nbytes])


def parse_sfx(seg):
    cnt = struct.unpack_from('<I', seg, 13)[0]
    off = 17
    layers = []
    for _ in range(cnt):
        s, off = read_str(seg, off)
        trail = seg[off:off + 52]
        fl = [struct.unpack_from('<f', trail, i * 4)[0] for i in range(13)]
        layers.append(dict(sample=s, stem=stem_of(s),
                           vol=fl[0], pan=fl[1], f2=fl[2]))
        off += 52
    if off != len(seg):
        raise ValueError(f'Sfx segment length mismatch {off} != {len(seg)}')
    return layers


def parse_sfxseq(seg):
    cnt = struct.unpack_from('<I', seg, 4)[0]
    delay = struct.unpack_from('<f', seg, 28)[0]
    target, end = read_str(seg, 32)
    if cnt != 1 or end != len(seg):
        raise ValueError(f'SfxSeq segment mismatch cnt={cnt} end={end} '
                         f'len={len(seg)}')
    return dict(delay=delay, target=target)


def parse_group(seg):
    cnt = struct.unpack_from('<I', seg, 36)[0]
    off = 40
    members = []
    for _ in range(cnt):
        s, off = read_str(seg, off)
        members.append(s)
    # Trailing u32 is 1 in the config banks but 2 in some venue-bank
    # groups (theatre/fest/arena/stone `claps`); accept either.
    if off + 4 != len(seg) or struct.unpack_from('<I', seg, off)[0] not in (1, 2):
        raise ValueError('RandomGroupSeq segment mismatch')
    return members


def parse_serial_group(seg):
    # SerialGroupSeq (venue banks, e.g. `blew_bignote.cue`):
    # same 40-byte header layout as RandomGroupSeq (u32 count @36 then
    # that many name strings) but no trailing u32; members are played
    # in order (WaitSeq.cue first, then the random blewbignote group).
    cnt = struct.unpack_from('<I', seg, 36)[0]
    off = 40
    members = []
    for _ in range(cnt):
        s, off = read_str(seg, off)
        members.append(s)
    if off != len(seg):
        raise ValueError('SerialGroupSeq segment mismatch')
    return members


def parse_wait(seg):
    # WaitSeq (venue banks): 40-byte segment; the last two f32 words
    # (@32/@36, 0.3/0.15 on disc) are its wait bounds. Recorded for the
    # manifest only (no audio of its own).
    if len(seg) < 40:
        raise ValueError('WaitSeq segment truncated')
    return dict(f32_at_32=struct.unpack_from('<f', seg, 32)[0],
                f32_at_36=struct.unpack_from('<f', seg, 36)[0])


def parse_banks(expanded):
    banks = collections.OrderedDict()
    for key, rel in BANK_SOURCES:
        path = os.path.join(expanded, rel)
        _hdr, _chunks, inner = parse_container(open(path, 'rb').read(), rel)
        root = parse_root_dir(inner)
        segs = split_segments(inner)
        # split_segments keeps the empty tail after the final terminator:
        # segments are [root, entry0, ..., entryN-1, b''].
        if len(segs) - 2 != len(root['entries']) or segs[-1][1] != b'':
            raise RuntimeError(
                f'{rel}: {len(root["entries"])} Dir entries but '
                f'{len(segs) - 2} terminator segments; refusing to guess')
        bank = dict(key=key, rel=rel, samples={}, sfx={}, seqs={}, groups={},
                    serials={}, waits={}, order=[])
        for i, (typ, name) in enumerate(root['entries']):
            seg = segs[i + 1][1]
            bank['order'].append((typ, name))
            if typ == 'SynthSample':
                rec = parse_sample(seg, name)
                rec['stem'] = stem_of(name)
                rec['bank'] = key
                rec['hash'] = hashlib.sha256(rec['adpcm']).hexdigest()
                bank['samples'][rec['stem']] = rec
            elif typ == 'Sfx':
                bank['sfx'][name] = parse_sfx(seg)
            elif typ == 'SfxSeq':
                bank['seqs'][name] = parse_sfxseq(seg)
            elif typ == 'RandomGroupSeq':
                bank['groups'][name] = parse_group(seg)
            elif typ == 'SerialGroupSeq':
                bank['serials'][name] = parse_serial_group(seg)
            elif typ == 'WaitSeq':
                bank['waits'][name] = parse_wait(seg)
            else:
                raise RuntimeError(f'{rel}: unknown entry type {typ} {name}')
        banks[key] = bank
    return banks


def decode_vag(adpcm, nsamp):
    """PS-ADPCM decode (same maths as tools/vgs2wav.c decode_frame)."""
    out = []
    h1 = h2 = 0
    for off in range(0, len(adpcm), 16):
        f = adpcm[off:off + 16]
        if len(f) < 16:
            break
        coef = min((f[0] >> 4) & 0xF, 4)
        shift = f[0] & 0xF
        if shift > 12:
            shift = 9
        sf = 12 - shift
        for i in range(28):
            nib = f[2 + (i >> 1)]
            n = (nib >> 4) if i & 1 else (nib & 0xF)
            if n >= 8:
                n -= 16
            s = (n << sf) + ((COEF_POS[coef] * h1 + COEF_NEG[coef] * h2) >> 6)
            s = -32768 if s < -32768 else 32767 if s > 32767 else s
            out.append(s)
            h2, h1 = h1, s
            if len(out) >= nsamp:
                return out
    return out


def category_for(stem, bankkey):
    s = stem.lower()
    if bankkey == 'practice' or s.startswith('beatbox_') or s == 'click1':
        return 'practice'
    if bankkey == 'song_default' or s == 'mayhem_sharp02':
        return 'misc'
    if s.startswith(('s101', 's199', 's206')) or s.startswith('bkgd_') \
            or s == 'tuningcomplete':
        return 'tutorial'
    if s.startswith(('button_', 'cash_', 'cheat', 'store_')) or s == 'toolbar':
        return 'ui'
    if s.startswith('slider_crowd') or s in ('flush', 'postshow_loop2',
                                             'meta_crowdlp1'):
        return 'crowd'
    if s.startswith('slider_') or s.startswith('nowbar_'):
        return 'ui'
    if s.startswith('crowd_') or s.startswith('clap') or s == 'song_lose1':
        return 'crowd'
    if s.startswith('blewbignote'):
        return 'gameplay'
    if s.startswith('meta_'):
        return 'meta'
    if s.startswith(('miss_', 'sp_', 'streak_', 'track_', 'meter_', 'beat_')):
        return 'gameplay'
    return 'gameplay' if bankkey == 'ingame' else 'ui' if bankkey == 'metagame' \
        else 'misc'


# ---------------------------------------------------------------------------
def vgs_header(path):
    d = open(path, 'rb').read(0x80)
    if d[:4] != b'VgS!':
        raise ValueError(f'{path}: not a VGS file')
    chs = []
    for i in range(8):
        rate, frames = struct.unpack_from('<II', d, 8 + i * 8)
        if not rate:
            break
        chs.append((rate, frames))
    dur = max(fr * 28.0 / rate for rate, fr in chs)
    return chs, dur


def flatten(node, out):
    t, v = node
    if t == 'parent':
        for c in v:
            flatten(c, out)
    else:
        out.append((t, v))
    return out


def find_crowd_node(items):
    def rec(node):
        t, v = node
        if t != 'parent':
            return None
        if v and v[0] == ('str', 'crowd'):
            return node
        for c in v:
            r = rec(c)
            if r:
                return r
        return None
    for it in items:
        r = rec(it)
        if r:
            return r
    return None


def _pan_and_loop_ms(toks, stem_ix):
    """Raw `pan <int>` token after a crowd stem and the optional
    `loop_ms <start> <end>` pair (encore_outro in every venue dtb:
    the seamless loop window inside the outro stream). The pan token
    is kept verbatim (values 1/3, battle intro 34): its unit is not
    documented anywhere on disc, so sfx_meta records it raw and the
    hosts do not invent a pan law from it."""
    pan, loop_ms = None, None
    j = stem_ix + 1
    while j < len(toks):
        if toks[j] == ('str', 'pan') and j + 1 < len(toks) \
                and toks[j + 1][0] in ('int', 'float'):
            pan = toks[j + 1][1]
            j += 2
        elif toks[j] == ('str', 'loop_ms') and j + 2 < len(toks) \
                and toks[j + 1][0] in ('int', 'float') \
                and toks[j + 2][0] in ('int', 'float'):
            loop_ms = (int(toks[j + 1][1]), int(toks[j + 2][1]))
            j += 3
        else:
            break
    return pan, loop_ms


def parse_venue_crowd(expanded, venue):
    """Map source stream stem -> {state, vol(s), excitement(s), pan,
    loop_ms} from world/<venue>/gen/<venue>.dtb sound.crowd
    (intro/levels/encore_*)."""
    path = os.path.join(expanded, f'world/{venue}/gen/{venue}.dtb')
    out = {}
    if not os.path.isfile(path):
        return out
    crowd = find_crowd_node(dtb_parse(open(path, 'rb').read()))
    if not crowd:
        return out
    for child in crowd[1][1:]:
        toks = flatten(child, [])
        if not toks or toks[0][0] != 'str':
            continue
        head = toks[0][1]
        if head in ('intro', 'encore_intro', 'encore_outro'):
            if len(toks) >= 3 and toks[2][0] == 'str':
                pan, loop_ms = _pan_and_loop_ms(toks, 2)
                out[toks[2][1]] = dict(state=head, vol=toks[1][1],
                                       excitement='', pan=pan,
                                       loop_ms=loop_ms)
        elif head == 'levels':
            i = 1
            while i + 2 < len(toks):
                if toks[i][0] == 'str' and toks[i][1].startswith('kExcitement'):
                    exc, vol, stem = toks[i][1], toks[i + 1][1], toks[i + 2][1]
                    state = EXCITEMENT_STATE.get(exc, 'norm')
                    pan, loop_ms = _pan_and_loop_ms(toks, i + 2)
                    rec = out.setdefault(stem, dict(state=state, vol=vol,
                                                    excitement=exc))
                    if pan is not None and rec.get('pan') is None:
                        rec['pan'] = pan
                    if loop_ms is not None and rec.get('loop_ms') is None:
                        rec['loop_ms'] = loop_ms
                    # Great and Peak share the good stream at different
                    # volumes; keep the first (Great) volume, as before,
                    # and record the Peak volume for the manifest.
                    if rec['state'] != state:
                        rec.setdefault('also', []).append(exc)
                    elif exc not in rec.get('excitement', ''):
                        if exc == 'kExcitementPeak':
                            rec.setdefault('peak_vol', vol)
                        rec['excitement'] = (rec['excitement'] + '+' + exc) \
                            if rec.get('excitement') else exc
                    i += 3
                else:
                    i += 1
    return out


def parse_metamusic(expanded):
    """config/gen/synth.dtb metamusic block: the looped menu-music
    stream list (the 9 sfx/streams/metaloop*.vgs), its volume/fade and
    the background meta_people sequence timing."""
    path = os.path.join(expanded, 'config/gen/synth.dtb')
    out = dict(names=[], volume_db=None, fade_rate=None, bg_sequence='',
               bg_min_sec=0, bg_max_sec=0)
    if not os.path.isfile(path):
        return out
    def find(node, key):
        t, v = node
        if t != 'parent':
            return None
        if v and v[0] == ('str', key):
            return node
        for c in v:
            r = find(c, key)
            if r is not None:
                return r
        return None
    meta = None
    for it in dtb_parse(open(path, 'rb').read()):
        meta = find(it, 'metamusic')
        if meta is not None:
            break
    if meta is None:
        return out
    toks = flatten(meta, [])
    for i, (t, v) in enumerate(toks):
        if (t, v) == ('str', 'volume') and i + 1 < len(toks):
            out['volume_db'] = float(toks[i + 1][1])
        elif (t, v) == ('str', 'fade_rate') and i + 1 < len(toks):
            out['fade_rate'] = float(toks[i + 1][1])
        elif (t, v) == ('str', 'music'):
            j = i + 1
            while j < len(toks) and toks[j][0] == 'str' \
                    and toks[j][1] not in ('background_sfx',):
                out['names'].append(toks[j][1])
                j += 1
        elif (t, v) == ('str', 'sequence') and i + 1 < len(toks):
            out['bg_sequence'] = str(toks[i + 1][1])
        elif (t, v) == ('str', 'min_delay_sec') and i + 1 < len(toks):
            out['bg_min_sec'] = int(toks[i + 1][1])
        elif (t, v) == ('str', 'max_delay_sec') and i + 1 < len(toks):
            out['bg_max_sec'] = int(toks[i + 1][1])
    return out


def _top_item(items, head):
    def flat1(node, out):
        t, v = node
        if t == 'parent':
            for c in v:
                flat1(c, out)
        else:
            out.append((t, v))
        return out
    for it in items:
        f = flat1(it, [])
        if f and f[0] == ('str', head):
            return f
    return []


def parse_sound_extra(expanded):
    """Remaining config/gen/sound.dtb audio tokens not already in
    sfx_meta: crowd_reactions, the streaming_vo volume, the
    song_select fade/loop/attenuation triple and the practice default
    speeds list."""
    out = dict(crowd_reactions=None, tut_vo_volume_db=None,
               song_select_fade_rate=None, song_select_loop_forever=None,
               song_select_attenuation_db=None, practice_default_speeds=[])
    path = os.path.join(expanded, 'config/gen/sound.dtb')
    if not os.path.isfile(path):
        return out
    items = dtb_parse(open(path, 'rb').read())
    # Walk every top-level item's flattened tokens (the file is a flat
    # list of (key value...) nodes; nested blocks flatten linearly).
    toks = []
    for it in items:
        toks.extend(flatten(it, []))
    for i, (t, v) in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else (None, None)
        if (t, v) == ('str', 'crowd_reactions'):
            out['crowd_reactions'] = 1 if str(nxt[1]).upper() == 'TRUE' else 0
        elif (t, v) == ('str', 'volume') and out['tut_vo_volume_db'] is None \
                and i > 0 and ('str', 'streaming_vo') in toks[max(0, i - 3):i]:
            out['tut_vo_volume_db'] = float(nxt[1])
        elif (t, v) == ('str', 'fade_rate'):
            out['song_select_fade_rate'] = float(nxt[1])
        elif (t, v) == ('str', 'loop_forever'):
            out['song_select_loop_forever'] = \
                1 if str(nxt[1]).upper() == 'TRUE' else 0
        elif (t, v) == ('str', 'attenuation'):
            out['song_select_attenuation_db'] = float(nxt[1])
        elif (t, v) == ('str', 'default_speeds'):
            j = i + 1
            while j < len(toks) and toks[j][0] == 'int':
                out['practice_default_speeds'].append(int(toks[j][1]))
                j += 1
    return out


def parse_synth_fx(expanded):
    """config/gen/synth.dtb iop limits + fx cores (chain flag and the
    two core_0/core_1 parameter sets)."""
    out = dict(max_streams=None, spu_buffers=None, max_slip=None,
               fx_chain=None, fx_cores=[])
    path = os.path.join(expanded, 'config/gen/synth.dtb')
    if not os.path.isfile(path):
        return out
    items = dtb_parse(open(path, 'rb').read())
    for head in ('iop', 'fx'):
        toks = _top_item(items, head)
        cur = None
        for i, (t, v) in enumerate(toks):
            nxt = toks[i + 1] if i + 1 < len(toks) else (None, None)
            if head == 'iop':
                if (t, v) == ('str', 'max_streams'):
                    out['max_streams'] = int(nxt[1])
                elif (t, v) == ('str', 'spu_buffers'):
                    out['spu_buffers'] = int(nxt[1])
                elif (t, v) == ('str', 'max_slip'):
                    out['max_slip'] = int(nxt[1])
            else:
                if (t, v) == ('str', 'chain'):
                    out['fx_chain'] = 1 if str(nxt[1]).upper() == 'TRUE' else 0
                elif (t, v) == ('str', 'core_0') or (t, v) == ('str', 'core_1'):
                    cur = dict(core=v)
                    out['fx_cores'].append(cur)
                elif cur is not None and (t, v) == ('str', 'mode'):
                    cur['mode'] = str(nxt[1])
                elif cur is not None and (t, v) == ('str', 'volume'):
                    cur['volume_db'] = float(nxt[1])
                elif cur is not None and (t, v) == ('str', 'delay'):
                    cur['delay_sec'] = float(nxt[1])
                elif cur is not None and (t, v) == ('str', 'feedback'):
                    cur['feedback_db'] = int(nxt[1])
    return out


MODE_AUDIO_KEYS = ('crowd_audio', 'crowd_rating_active', 'encore_fx',
                   'star_power_disable', 'blown_streak_feedback')


def parse_modes_audio(expanded):
    """config/gen/modes.dtb audio-relevant flags per mode block
    (defaults/practice/tutorial/career/attract/...)."""
    out = {}
    path = os.path.join(expanded, 'config/gen/modes.dtb')
    if not os.path.isfile(path):
        return out
    items = dtb_parse(open(path, 'rb').read())
    for it in items:
        toks = flatten(it, [])
        if not toks or toks[0][0] != 'str':
            continue
        mode = toks[0][1]
        flags = {}
        for i, (t, v) in enumerate(toks):
            if (t, v) == ('str', 'crowd_audio') and i + 1 < len(toks):
                flags['crowd_audio'] = \
                    1 if str(toks[i + 1][1]).upper() == 'TRUE' else 0
            elif t == 'str' and v in MODE_AUDIO_KEYS and i + 1 < len(toks) \
                    and isinstance(toks[i + 1][1], str) \
                    and str(toks[i + 1][1]).upper() in ('TRUE', 'FALSE'):
                flags[v] = 1 if str(toks[i + 1][1]).upper() == 'TRUE' else 0
        if flags:
            out[mode] = flags
    return out


def state_from_stem(stem):
    m = re.search(r'_(intro|danger|poor|norm|good)$', stem)
    if m:
        return 'intro' if m.group(1) == 'intro' else m.group(1)
    if 'encore' in stem and 'intro' in stem:
        return 'encore_intro'
    if 'encore' in stem and 'outro' in stem:
        return 'encore_outro'
    return 'norm'


# ---------------------------------------------------------------------------
def build_inventory(expanded):
    banks = parse_banks(expanded)
    # Unique samples (priority-bank adpcm kept).
    samples = {}
    for key, _rel in BANK_SOURCES:
        for stem, rec in banks[key]['samples'].items():
            cur = samples.setdefault(stem, dict(rec, banks=[], hashes={}))
            cur['banks'].append(key)
            cur['hashes'][key] = rec['hash']
    for rec in samples.values():
        rec['hash_mismatch'] = len(set(rec['hashes'].values())) > 1
        rec['duration'] = rec['samples'] / rec['rate']
        rec['category'] = category_for(rec['stem'], rec['bank'])

    # Cue references per sample + single-sample aliases.
    sample_cues = collections.defaultdict(list)
    aliases = {}
    alias_conflicts = []
    multilayer = []  # (bank, cue name, layers)
    unresolved = []
    for key, _rel in BANK_SOURCES:
        bank = banks[key]
        for cuename, layers in bank['sfx'].items():
            stems = [l['stem'] for l in layers]
            for st in set(stems):
                if st in samples:
                    sample_cues[st].append((key, cuename, layers))
            if len(set(stems)) != 1:
                multilayer.append((key, cuename, layers))
                continue
            cid = cue_id_of(cuename)
            if cid == stems[0]:
                continue
            if key in VENUES:
                # Venue-bank cue names (clap1, crowd_win, ...) collide
                # across venues; prefix them so each venue's cue is a
                # distinct sfx_meta id (samples keep on-disc stems).
                cid = f'{key}_{cid}'
            if stems[0] not in samples:
                unresolved.append((key, cuename, stems[0]))
                continue
            if cid in samples:
                alias_conflicts.append((cid, key, cuename, stems[0],
                                        'cue id is itself a sample id'))
                continue
            if cid in aliases and aliases[cid]['sample'] != stems[0]:
                alias_conflicts.append((cid, key, cuename, stems[0],
                                        f"kept {aliases[cid]['bank']}:"
                                        f"{aliases[cid]['sample']}"))
                continue
            aliases.setdefault(cid, dict(id=cid, sample=stems[0], bank=key,
                                         cue=cuename, layers=layers))

    # Groups resolved per bank (group -> seq -> cue -> sample stems).
    group_rows = []
    for key, _rel in BANK_SOURCES:
        bank = banks[key]
        for gname, members in bank['groups'].items():
            rows = []
            for seqname in members:
                seq = bank['seqs'].get(seqname)
                if not seq:
                    rows.append((seqname, '?', '?'))
                    continue
                layers = bank['sfx'].get(seq['target'], [])
                rows.append((seqname, seq['target'],
                             ','.join(l['stem'] for l in layers) or '?'))
            group_rows.append((key, gname, rows))
        for gname, members in bank.get('serials', {}).items():
            # SerialGroupSeq members are group/seq names played in
            # order (e.g. WaitSeq.cue, then the random group).
            group_rows.append((key, gname + ' (serial)',
                               [(m, '', '') for m in members]))

    # Streams.
    crowd, menu_streams, backing = [], [], []
    for venue in VENUES:
        vmap = parse_venue_crowd(expanded, venue)
        sdir = os.path.join(expanded, f'world/{venue}/streams')
        for p in (sorted(os.listdir(sdir)) if os.path.isdir(sdir) else []):
            if not p.endswith('.vgs'):
                continue
            stem = p[:-4]
            chs, dur = vgs_header(os.path.join(sdir, p))
            info = vmap.get(stem, {})
            state = info.get('state') or state_from_stem(stem)
            if stem == 'wingame':
                state, sid = 'win', 'wingame'
            elif state == 'intro':
                sid = f'{venue}_crowd_intro'
            elif state.startswith('encore'):
                sid = f'{venue}_{state}'
            else:
                sid = f'{venue}_crowd_{state}'
            crowd.append(dict(id=sid, venue=venue, state=state, stem=stem,
                              src=f'world/{venue}/streams/{p}',
                              chs=chs, duration=dur,
                              size=os.path.getsize(os.path.join(sdir, p)),
                              vol=info.get('vol'), excitement=info.get('excitement', ''),
                              peak_vol=info.get('peak_vol'),
                              pan=info.get('pan'), loop_ms=info.get('loop_ms'),
                              loop=1 if state in ('danger', 'poor', 'norm', 'good',
                                                   'encore_outro', 'win') else 0))
    crowd.sort(key=lambda r: (VENUES.index(r['venue']),
                              CROWD_STATE_ORDER.index(r['state']), r['id']))
    sdir = os.path.join(expanded, 'sfx/streams')
    for p in sorted(os.listdir(sdir)):
        if p.endswith('.vgs'):
            chs, dur = vgs_header(os.path.join(sdir, p))
            menu_streams.append(dict(id=p[:-4], stem=p[:-4],
                                     src=f'sfx/streams/{p}', chs=chs,
                                     duration=dur,
                                     size=os.path.getsize(os.path.join(sdir, p)),
                                     category='menu_music',
                                     loop=1 if p.startswith('metaloop') else 0))
    for p in sorted(os.listdir(os.path.join(expanded, 'tutorial'))):
        if re.fullmatch(r'tutorial\d+\.vgs', p):
            chs, dur = vgs_header(os.path.join(expanded, 'tutorial', p))
            backing.append(dict(id=p[:-4], stem=p[:-4],
                                src=f'tutorial/{p}', chs=chs, duration=dur,
                                size=os.path.getsize(os.path.join(expanded, 'tutorial', p)),
                                category='tutorial_backing', loop=0))

    # Root SFX entries (samples + aliases + streams), sorted by id.
    entries = {}
    for stem, rec in samples.items():
        entries[stem] = dict(id=stem, file=stem + '.ogg', kind='sample',
                             category=rec['category'], loop=rec['loop'],
                             sample=stem)
    for cid, al in aliases.items():
        entries[cid] = dict(id=cid, file=cid + '.ogg', kind='alias',
                            category=samples[al['sample']]['category'],
                            loop=samples[al['sample']]['loop'],
                            sample=al['sample'])
    for rec in crowd:
        entries[rec['id']] = dict(id=rec['id'], file=rec['id'] + '.ogg',
                                  kind='vgs', category='crowd',
                                  loop=rec['loop'], stream=rec)
    for rec in menu_streams + backing:
        entries[rec['id']] = dict(id=rec['id'], file=rec['id'] + '.ogg',
                                  kind='vgs', category=rec['category'],
                                  loop=rec['loop'], stream=rec)
    sfx_list = [entries[k] for k in sorted(entries)]
    sfx_index = {e['id']: i for i, e in enumerate(sfx_list)}

    # Tutorial voice.
    tut_root = os.path.join(expanded, 'tutorial/streams')
    langs = sorted(d for d in os.listdir(tut_root)
                   if os.path.isdir(os.path.join(tut_root, d)))
    tut = {}
    for lang in langs:
        files = {}
        for p in sorted(os.listdir(os.path.join(tut_root, lang))):
            if p.endswith('.vgs'):
                chs, dur = vgs_header(os.path.join(tut_root, lang, p))
                files[p[:-4]] = dict(stem=p[:-4], lang=lang,
                                     src=f'tutorial/streams/{lang}/{p}',
                                     chs=chs, duration=dur,
                                     size=os.path.getsize(os.path.join(tut_root, lang, p)))
        tut[lang] = files
    eng_ids = sorted(tut.get('eng', {}))
    vo_items = dtb_parse(open(os.path.join(expanded,
                                           'tutorial/gen/tutorial_vo.dtb'), 'rb').read())
    vo = []
    for it in vo_items:
        ch = it[1]
        vo.append((ch[0][1], [c[1].lower() for c in ch[1:]]))
    return dict(banks=banks, samples=samples, aliases=aliases,
                alias_conflicts=alias_conflicts, multilayer=multilayer,
                unresolved=unresolved, sample_cues=sample_cues,
                group_rows=group_rows, crowd=crowd,
                menu_streams=menu_streams, backing=backing,
                sound_extra=parse_sound_extra(expanded),
                synth_fx=parse_synth_fx(expanded),
                modes_audio=parse_modes_audio(expanded),
                metamusic=parse_metamusic(expanded),
                sfx_list=sfx_list, sfx_index=sfx_index,
                tut=tut, langs=langs, eng_ids=eng_ids, vo=vo)


# ---------------------------------------------------------------------------
def blood_str(s):
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'


def write_meta(inv):
    samples, sfx = inv['samples'], inv['sfx_list']
    eng_ids, tut = inv['eng_ids'], inv['tut']
    tut_ix = {s: i for i, s in enumerate(eng_ids)}
    vo_flat, vo_start = [], [0]
    for _key, sids in inv['vo']:
        for sid in sids:
            vo_flat.append(tut_ix.get(sid, 65535))
        vo_start.append(len(vo_flat))
    L = ['namespace sfx_meta', '',
         '// Generated by tools/build_sfx_assets.py from the expanded PS2 disc',
         '// tree (Milo sound banks + world/sfx/tutorial VGS streams).',
         '// Do not edit by hand; rerun the builder to regenerate.',
         '//',
         '// Host contract: play SFX_FILE[i] (or a CROWD entry\'s file) from',
         '// port/web/data/sfx/ (web: ./data/sfx/<file>). Tutorial voice is',
         '// TUTORIAL_FILE[i] = tutorial/eng/<id>.ogg under the same root;',
         '// other languages use the same relative rule with their lang dir.',
         '// Generated .ogg files are not committed; build them with',
         '// tools/build_sfx_assets.py (see docs/sfx_audio_manifest.md).',
         '']
    def wcount(name, n):
        L.append(f'pub const {name}: u64 = {n}u64')
    def wstrs(name, vals):
        L.append(f'pub const {name}: [str; {len(vals)}] = [')
        for v in vals:
            L.append(f'    {blood_str(v)},')
        L.append(']')
        L.append('')
    def wnums(name, vals, ty):
        L.append(f'pub const {name}: [{ty}; {len(vals)}] = [')
        for i in range(0, len(vals), 16):
            L.append('    ' + ', '.join(f'{v}{ty}' for v in vals[i:i + 16]) + ',')
        L.append(']')
        L.append('')

    wcount('SFX_COUNT', len(sfx))
    wcount('SAMPLE_COUNT', len(samples))
    wcount('ALIAS_COUNT', len(inv['aliases']))
    wcount('CROWD_COUNT', len(inv['crowd']))
    wcount('MENU_STREAM_COUNT', len(inv['menu_streams']))
    wcount('TUTORIAL_BACKING_COUNT', len(inv['backing']))
    wcount('TUTORIAL_STREAM_COUNT', len(eng_ids))
    wcount('TUTORIAL_ALL_COUNT', sum(len(v) for v in tut.values()))
    wcount('TUTORIAL_LANG_COUNT', len(inv['langs']))
    wcount('VO_COUNT', len(inv['vo']))
    wcount('VO_STREAM_COUNT', len(vo_flat))
    L.append('')
    wstrs('SFX_IDS', [e['id'] for e in sfx])
    wstrs('SFX_FILE', [e['file'] for e in sfx])
    wstrs('SFX_CATEGORY', [e['category'] for e in sfx])
    wnums('SFX_LOOP', [e['loop'] for e in sfx], 'u8')
    wstrs('CROWD_IDS', [r['id'] for r in inv['crowd']])
    wstrs('CROWD_VENUE', [r['venue'] for r in inv['crowd']])
    wstrs('CROWD_STATE', [r['state'] for r in inv['crowd']])
    wnums('CROWD_SFX', [inv['sfx_index'][r['id']] for r in inv['crowd']], 'u16')
    # Per-crowd-stream venue-dtb data (aligned with CROWD_IDS):
    # volume in tenths of a dB (9999 = none on disc, e.g. wingame),
    # the raw `pan` token (9999 = none; unit undocumented, see
    # parse_venue_crowd), and the encore_outro seamless loop window
    # (0/0 = none -> loop the whole file).
    wnums('CROWD_DB_X10', [9999 if r['vol'] is None else int(round(float(r['vol']) * 10))
                           for r in inv['crowd']], 'i16')
    wnums('CROWD_PAN_RAW', [9999 if r.get('pan') is None else int(round(float(r['pan'])))
                            for r in inv['crowd']], 'i16')
    wnums('CROWD_LOOP_START_MS', [(r.get('loop_ms') or (0, 0))[0]
                                  for r in inv['crowd']], 'u32')
    wnums('CROWD_LOOP_END_MS', [(r.get('loop_ms') or (0, 0))[1]
                                for r in inv['crowd']], 'u32')
    # Peak (kExcitementPeak) volume in tenths of a dB for the shared
    # `good` stream (9999 = the stream has no Peak entry on disc).
    wnums('CROWD_PEAK_DB_X10', [9999 if r.get('peak_vol') is None
                                else int(round(float(r['peak_vol']) * 10))
                                for r in inv['crowd']], 'i16')
    mm = inv.get('metamusic') or dict(names=[], volume_db=None, fade_rate=None,
                                     bg_sequence='', bg_min_sec=0, bg_max_sec=0)
    wcount('METAMUSIC_COUNT', len(mm['names']))
    wstrs('METAMUSIC_NAMES', mm['names'])
    L.append(f"pub const METAMUSIC_VOLUME_DB: f32 = {mm['volume_db'] if mm['volume_db'] is not None else 0.0}")
    L.append(f"pub const METAMUSIC_FADE_RATE: f32 = {mm['fade_rate'] if mm['fade_rate'] is not None else 0.0}")
    L.append(f"pub const METAMUSIC_BG_SEQUENCE: str = {blood_str(mm['bg_sequence'])}")
    L.append(f"pub const METAMUSIC_BG_MIN_SEC: u32 = {mm['bg_min_sec']}u32")
    L.append(f"pub const METAMUSIC_BG_MAX_SEC: u32 = {mm['bg_max_sec']}u32")
    L.append('')
    se = inv.get('sound_extra') or {}
    def _u8(v):
        return 0 if v is None else int(v)
    def _f(v):
        return 0.0 if v is None else float(v)
    L.append(f"pub const SOUND_CROWD_REACTIONS: u8 = {_u8(se.get('crowd_reactions'))}u8")
    L.append(f"pub const SOUND_TUTORIAL_VO_VOLUME_DB: f32 = {_f(se.get('tut_vo_volume_db'))}")
    L.append(f"pub const SOUND_SONG_SELECT_FADE_RATE: f32 = {_f(se.get('song_select_fade_rate'))}")
    L.append(f"pub const SOUND_SONG_SELECT_LOOP_FOREVER: u8 = {_u8(se.get('song_select_loop_forever'))}u8")
    L.append(f"pub const SOUND_SONG_SELECT_ATTENUATION_DB: f32 = {_f(se.get('song_select_attenuation_db'))}")
    speeds = se.get('practice_default_speeds') or []
    L.append(f"pub const SOUND_PRACTICE_DEFAULT_SPEEDS: [u32; {len(speeds)}] = ["
             + ', '.join(f'{s}u32' for s in speeds) + ']')
    L.append('')
    fx = inv.get('synth_fx') or {}
    L.append(f"pub const SYNTH_IOP_MAX_STREAMS: u32 = {_u8(fx.get('max_streams'))}u32")
    L.append(f"pub const SYNTH_IOP_SPU_BUFFERS: u32 = {_u8(fx.get('spu_buffers'))}u32")
    L.append(f"pub const SYNTH_IOP_MAX_SLIP: u32 = {_u8(fx.get('max_slip'))}u32")
    L.append(f"pub const SYNTH_FX_CHAIN: u8 = {_u8(fx.get('fx_chain'))}u8")
    for ci, core in enumerate(fx.get('fx_cores') or []):
        pfx = f'SYNTH_FX_CORE{ci}_'
        L.append(f"pub const {pfx}MODE: str = {blood_str(core.get('mode', ''))}")
        L.append(f"pub const {pfx}VOLUME_DB: f32 = {_f(core.get('volume_db'))}")
        L.append(f"pub const {pfx}DELAY_SEC: f32 = {_f(core.get('delay_sec'))}")
        L.append(f"pub const {pfx}FEEDBACK_DB: i32 = {_u8(core.get('feedback_db'))}i32")
    L.append('')
    modes = inv.get('modes_audio') or {}
    def _mode_flag(mode, key):
        return _u8((modes.get(mode) or {}).get(key))
    L.append(f"pub const MODES_DEFAULT_CROWD_AUDIO: u8 = {_mode_flag('defaults', 'crowd_audio')}u8")
    L.append(f"pub const MODES_PRACTICE_CROWD_AUDIO: u8 = {_mode_flag('practice', 'crowd_audio')}u8")
    L.append(f"pub const MODES_TUTORIAL_CROWD_AUDIO: u8 = {_mode_flag('tutorial', 'crowd_audio')}u8")
    L.append(f"pub const MODES_PRACTICE_CROWD_RATING_ACTIVE: u8 = {_mode_flag('practice', 'crowd_rating_active')}u8")
    L.append(f"pub const MODES_TUTORIAL_CROWD_RATING_ACTIVE: u8 = {_mode_flag('tutorial', 'crowd_rating_active')}u8")
    L.append(f"pub const MODES_PRACTICE_STAR_POWER_DISABLE: u8 = {_mode_flag('practice', 'star_power_disable')}u8")
    L.append(f"pub const MODES_ATTRACT_STAR_POWER_DISABLE: u8 = {_mode_flag('attract', 'star_power_disable')}u8")
    L.append(f"pub const MODES_DEFAULT_BLOWN_STREAK_FEEDBACK: u8 = {_mode_flag('defaults', 'blown_streak_feedback')}u8")
    L.append(f"pub const MODES_TUTORIAL_BLOWN_STREAK_FEEDBACK: u8 = {_mode_flag('tutorial', 'blown_streak_feedback')}u8")
    L.append(f"pub const MODES_DEFAULT_ENCORE_FX: u8 = {_mode_flag('defaults', 'encore_fx')}u8")
    L.append(f"pub const MODES_CAREER_ENCORE_FX: u8 = {_mode_flag('career', 'encore_fx')}u8")
    L.append('')
    wstrs('TUTORIAL_LANGS', inv['langs'])
    wstrs('TUTORIAL_IDS', eng_ids)
    wstrs('TUTORIAL_FILE', [f'tutorial/eng/{s}.ogg' for s in eng_ids])
    wstrs('VO_KEYS', [k for k, _ in inv['vo']])
    wnums('VO_STREAM_START', vo_start, 'u16')
    wnums('VO_STREAM', vo_flat, 'u16')
    L += ['pub fn sfx_index_of(id: str) -> i32 {',
          '    for i in 0..sfx_meta.SFX_COUNT {',
          '        if sfx_meta.SFX_IDS[i] == id { return i.to_i32() }',
          '    }',
          '    -1i32',
          '}',
          '',
          'pub fn tutorial_index_of(id: str) -> i32 {',
          '    for i in 0..sfx_meta.TUTORIAL_STREAM_COUNT {',
          '        if sfx_meta.TUTORIAL_IDS[i] == id { return i.to_i32() }',
          '    }',
          '    -1i32',
          '}',
          '']
    ix = inv['sfx_index']
    L += ['test "sfx_meta counts and paths match build_sfx_assets.py inventory" {',
          f'    assert sfx_meta.SAMPLE_COUNT == {len(samples)}u64',
          f'    assert sfx_meta.ALIAS_COUNT == {len(inv["aliases"])}u64',
          f'    assert sfx_meta.SFX_COUNT == {len(sfx)}u64',
          f'    assert sfx_meta.CROWD_COUNT == {len(inv["crowd"])}u64',
          f'    assert sfx_meta.TUTORIAL_STREAM_COUNT == {len(eng_ids)}u64',
          f'    assert sfx_meta.TUTORIAL_ALL_COUNT == {sum(len(v) for v in tut.values())}u64',
          f'    assert sfx_meta.VO_COUNT == {len(inv["vo"])}u64',
          f'    assert sfx_meta.VO_STREAM_COUNT == {len(vo_flat)}u64',
          f'    assert sfx_meta.sfx_index_of("button_play1") == {ix.get("button_play1", -1)}i32',
          f'    assert sfx_meta.sfx_index_of("cash_award") == {ix.get("cash_award", -1)}i32',
          f'    assert sfx_meta.sfx_index_of("slider_crowd1") == {ix.get("slider_crowd1", -1)}i32',
          f'    assert sfx_meta.tutorial_index_of("v10001") == {tut_ix.get("v10001", -1)}i32',
          f'    assert sfx_meta.SFX_FILE[{ix.get("button_play1", 0)}u64] == "button_play1.ogg"',
          f'    assert sfx_meta.SFX_FILE[{ix.get("cash_award", 0)}u64] == "cash_award.ogg"',
          '    for i in 0..sfx_meta.SFX_COUNT {',
          '        assert sfx_meta.SFX_IDS[i] != ""',
          '        assert sfx_meta.SFX_FILE[i] != ""',
          '        assert sfx_meta.SFX_CATEGORY[i] != ""',
          '    }',
          '    for c in 0..sfx_meta.CROWD_COUNT {',
          '        assert sfx_meta.CROWD_SFX[c].to_u64() < sfx_meta.SFX_COUNT',
          '        assert sfx_meta.SFX_IDS[sfx_meta.CROWD_SFX[c].to_u64()] == sfx_meta.CROWD_IDS[c]',
          '        assert sfx_meta.CROWD_DB_X10[c] == 9999i16 || (sfx_meta.CROWD_DB_X10[c] >= -300i16 && sfx_meta.CROWD_DB_X10[c] <= 100i16)',
          '        assert sfx_meta.CROWD_PAN_RAW[c] == 9999i16 || sfx_meta.CROWD_PAN_RAW[c] >= 0i16',
          '        assert sfx_meta.CROWD_PEAK_DB_X10[c] == 9999i16 || (sfx_meta.CROWD_PEAK_DB_X10[c] >= -300i16 && sfx_meta.CROWD_PEAK_DB_X10[c] <= 100i16)',
          '        assert sfx_meta.CROWD_LOOP_END_MS[c] == 0u32 || sfx_meta.CROWD_LOOP_START_MS[c] < sfx_meta.CROWD_LOOP_END_MS[c]',
          '    }',
          f'    assert sfx_meta.METAMUSIC_COUNT == {len(mm["names"])}u64',
          '    assert sfx_meta.METAMUSIC_NAMES[0u64] == "metaloop1_warpigs"',
          '    assert sfx_meta.METAMUSIC_VOLUME_DB == -6.0',
          '    assert sfx_meta.METAMUSIC_FADE_RATE == 1.0',
          '    assert sfx_meta.VO_STREAM_START[0u64] == 0u16',
          '    assert sfx_meta.VO_STREAM_START[sfx_meta.VO_COUNT] == sfx_meta.VO_STREAM_COUNT.to_u16()',
          '    for v in 0..sfx_meta.VO_COUNT {',
          '        assert sfx_meta.VO_STREAM_START[v] <= sfx_meta.VO_STREAM_START[v + 1u64]',
          '    }',
          '    for s in 0..sfx_meta.VO_STREAM_COUNT {',
          '        let ix = sfx_meta.VO_STREAM[s].to_u32()',
          '        assert ix == 65535u32 || ix.to_u64() < sfx_meta.TUTORIAL_STREAM_COUNT',
          '    }',
          '}']
    open(META_PATH, 'w').write('\n'.join(L) + '\n')


# ---------------------------------------------------------------------------
def fmt_dur(x):
    return f'{x:.2f}'


def write_manifest(inv):
    samples, banks = inv['samples'], inv['banks']
    L = ['# GH2 SFX / crowd / tutorial audio manifest',
         '',
         'Generated by `tools/build_sfx_assets.py`. Do not edit by hand;',
         'rerun the builder (see "Rebuilding" below) after changing sources.',
         'Generated `.ogg` files are **not committed** (`port/web/data/` is',
         'gitignored); this file plus `port/src/sfx_meta.blood` are the',
         'committed contract for the host audio engine.',
         '',
         '## Host contract',
         '',
         '- Core SFX / crowd / menu streams: `port/web/data/sfx/<SFX_FILE[i]>`',
         '  (web: `./data/sfx/<file>`). `SFX_IDS[i]` is the stable cue/sample id;',
         '  `SFX_FILE[i] == <id>.ogg`; `SFX_LOOP[i]` marks sample-header loops',
         '  and loop-style streams (crowd meter loops, metaloops).',
         '- Crowd: `CROWD_IDS/CROWD_VENUE/CROWD_STATE` + `CROWD_SFX` index into',
         '  the SFX tables. States: `intro danger poor norm good encore_intro',
         '  encore_outro win` (danger/poor/norm/good = rock-meter levels',
         '  Boot/Bad/Okay/Great+Peak per world/<venue>/gen/<venue>.dtb).',
         '- Tutorial voice: `TUTORIAL_FILE[i] = tutorial/eng/<id>.ogg` under the',
         '  same root; other languages are the identical relative paths with',
         '  `deu/esl/fre/ita` substituted (125 ids x 5 languages = 625 files',
         '  with `--all-tutorial`). `VO_*` maps tutorial_vo.dtb keys to',
         '  flattened `TUTORIAL_IDS` indices (`VO_STREAM_START` offsets;',
         '  65535 = referenced stream has no VGS file, see Unmapped).',
         '- RandomGroupSeq / SfxSeq groups are per-bank (see Groups below);',
         '  they are not merged in `sfx_meta.blood`. A host playing a group',
         '  picks a member sample id from the tables below. In particular',
         '  the `ui/gen/sfx.dtb` sequence names are groups, not files:',
         '  `button_play button_select button_toggle button_back.cue',
         '  sp_gemhit sp_awarded miss_gtr miss_bass meta_people meta_lick',
         '  mayhem` have no `<name>.ogg`; use their member sample ids',
         '  (single-sample defaults: `button_play1 button_select1',
         '  button_toggle1 button_back1` and the `button_error` alias).',
         '',
         '## Sources and formats',
         '']
    bau = sum(len(b['samples']) for b in banks.values())
    L.append(f'- Milo sound banks (config/gen/sound.dtb `banks`: game/meta/'
             f'tutorial, plus practice/song_default and the eight '
             f'per-venue world banks): {bau} SynthSample '
             f'objects in {len(banks)} banks, {len(samples)} unique sample '
             'ids after priority dedupe (ingame > metagame > practice > '
             'song_default > tutorial > battle > small1 > small2 > big > '
             'theatre > fest > arena > stone). Venue-bank cue ids are '
             'prefixed `<venue>_` (samples keep their venue-versioned '
             'stems).')
    for key, bank in banks.items():
        cnt = collections.Counter(t for t, _ in bank['order'])
        L.append(f'  - `{bank["rel"]}`: ' +
                 ', '.join(f'{cnt[k]} {k}' for k in sorted(cnt)))
    L.append('- SynthSample rev 5 (verified on all banks): packed after the '
             '`../samples/<src>.wav` path string: `u8 loop, i32 loop_start, '
             'i32 loop_end (-1 = none), i32 11, i32 2, i32 sample_count, '
             'i32 rate, i32 adpcm_bytes, u8 1`, then 16-byte PS-ADPCM frames '
             '(byte0 shift/coef, byte1 == 2 ignored, bytes 2-15 = 28 nibble '
             'samples, same maths as `tools/vgs2wav.c`), trimmed to '
             '`sample_count` at the header rate (22050 Hz except a few '
             '12000/16000 Hz samples).')
    L.append('- Sfx rev 4: `u32 layer_count` at offset 13, then per layer a '
             'sample-name string + 52 bytes (first floats: volume-like '
             'value, pan -1..1, third float). Most cues are 1 sample or the '
             'same sample twice panned L/R; see Multi-layer cues.')
    L.append('- SfxSeq rev 3: one (f32 delay @28, target cue string) entry '
             'in every disk sample. RandomGroupSeq rev 1: `u32 count` @36 '
             'then that many SfxSeq name strings.')
    L.append('- `config/gen/sound.dtb`: banks game/meta/tutorial, '
             '`crowd_volume -2 dB`, `crowd_reactions TRUE`, '
             '`crowd_audio_delay 1` (s), master -1.5 dB. '
             '`config/gen/synth.dtb`: metamusic loops = the 9 '
             '`sfx/streams/metaloop*.vgs`, background `meta_people` '
             'sequence every 10-20 s. `ui/gen/sfx.dtb` scripts map UI '
             'messages onto bank sequences: select/start -> '
             '`button_play`/`button_select`, scroll/focus -> '
             '`button_toggle`, bad select -> `button_error`, screen back '
             '-> `button_back.cue`. `config/gen/sfx_macros.dtb` names '
             '`track_unfurl`/`track_exp`; the `claps` macro resolves in '
             'the per-venue banks (`claps` RandomGroupSeq).')
    se = inv.get('sound_extra') or {}
    L.append('- `config/gen/sound.dtb` extras recorded in `sfx_meta`: '
             f"`crowd_reactions` = {se.get('crowd_reactions')}, "
             f"streaming_vo volume {se.get('tut_vo_volume_db')} dB, "
             f"song_select fade_rate {se.get('song_select_fade_rate')}, "
             f"loop_forever {se.get('song_select_loop_forever')}, "
             f"attenuation {se.get('song_select_attenuation_db')} dB "
             '(magnitude; Blood applies it negated), practice default '
             f"speeds {se.get('practice_default_speeds')}.")
    fx = inv.get('synth_fx') or {}
    cores = '; '.join(
        f"{c.get('core')}: {c.get('mode')} vol {c.get('volume_db')} dB "
        f"delay {c.get('delay_sec')} s feedback {c.get('feedback_db')} dB"
        for c in (fx.get('fx_cores') or []))
    L.append('- `config/gen/synth.dtb`: '
             f"iop max_streams {fx.get('max_streams')}, spu_buffers "
             f"{fx.get('spu_buffers')}, max_slip {fx.get('max_slip')}; "
             f"fx chain {fx.get('fx_chain')} ({cores}). The cores' "
             '-96 dB feedback makes repeat taps inaudible (~1.6e-5 '
             'linear); the EE side never renders a wet echo from them '
             '(no FX strings in the EE decomp; mixing is IOP-side), so '
             'the port records the table and renders no echo.')
    ma = inv.get('modes_audio') or {}
    L.append('- `config/gen/modes.dtb` audio flags recorded in '
             f"`sfx_meta` (MODES_*): {ma}. Practice/tutorial set "
             'crowd_audio/crowd_rating_active FALSE (the port mutes '
             'crowd there); practice/attract set star_power_disable '
             'TRUE; tutorial sets blown_streak_feedback FALSE; career '
             'sets encore_fx TRUE.')
    L.append('- Per-venue world banks (`world/<venue>/gen/<venue>_bank.'
             'milo_ps2`): crowd reaction cues (crowd_begin, crowd_win, '
             'crowd_lose, crowd_upto_*/crowd_dnto_*), clap1..6 + claps '
             'group, blewbignote_v<N>_1..5 cues under the '
             '`blew_bignote.cue` SerialGroupSeq (WaitSeq + random '
             'group), encore_yes/encore_no and vroom samples. Sample '
             'stems are venue-versioned; song_lose1 and the fest/stone '
             'crowd_v5_* stems are byte-identical across their venues.')
    cw = inv['crowd']
    L.append(f'- Crowd VGS streams: {len(cw)} files in '
             '`world/<venue>/streams/` (2ch, 22050/32250/44100 Hz), mapped '
             'by `world/gen/crowd.dtb` excitement levels and each venue '
             'dtb `sound.crowd` (volume dB + pan per state).')
    L.append(f'- Menu streams: {len(inv["menu_streams"])} VGS in '
             '`sfx/streams/` (metaloops, credits). Tutorial backing: '
             f'{len(inv["backing"])} 4ch VGS in `tutorial/tutorial*.vgs`.')
    tut = inv['tut']
    tot_dur = {k: sum(r['duration'] for r in v.values()) for k, v in tut.items()}
    L.append('- Tutorial voice: ' +
             ', '.join(f'{k} {len(v)} files/{sum(r["size"] for r in v.values())} B/'
                       f'{tot_dur[k]:.0f} s' for k, v in sorted(tut.items())) +
             ' (1ch VGS, 22050 Hz except placeholder_bleep 44100 Hz).')
    L.append('- Song VGS (`songs/<id>/`, 64 songs) is already handled by '
             '`tools/build_audio.py` and is not duplicated here.')
    L.append('')
    # Core samples.
    L.append('## Bank samples (SFX_IDS kind=sample)')
    L.append('')
    L.append('| id | category | loop | source bank / internal path | rate | '
             'duration s | cues referencing it |')
    L.append('|---|---|---|---|---|---|---|')
    for stem in sorted(samples):
        r = samples[stem]
        cues = sorted({f'{b}:{c}' for b, c, _ in inv['sample_cues'].get(stem, [])})
        note = ' (tutorial copy differs)' if r['hash_mismatch'] else ''
        L.append(f'| `{stem}` | {r["category"]} | {r["loop"]} | '
                 f'{r["bank"]} `{r["path"]}`{note} | {r["rate"]} | '
                 f'{fmt_dur(r["duration"])} | {", ".join(cues) or "-"} |')
    L.append('')
    # Aliases.
    L.append('## Single-sample cue aliases (SFX_IDS kind=alias)')
    L.append('')
    L.append('Sfx cue names that resolve (in at least one bank, priority '
             'order) to exactly one distinct sample stem and differ from it. '
             'The `.ogg` is a byte copy of the sample file.')
    L.append('')
    L.append('| cue id | sample id | bank | layers (vol, pan, f2) |')
    L.append('|---|---|---|---|')
    for cid in sorted(inv['aliases']):
        al = inv['aliases'][cid]
        lay = '; '.join(f'{l["vol"]:.3g},{l["pan"]:.3g},{l["f2"]:.3g}'
                        for l in al['layers'])
        L.append(f'| `{cid}` | `{al["sample"]}` | {al["bank"]} | {lay} |')
    L.append('')
    # Multi-layer.
    L.append('## Multi-sample cues (no single alias file)')
    L.append('')
    L.append('These Sfx cues layer >=2 distinct samples; play the listed '
             'sample files together (vol/pan are the layer floats).')
    L.append('')
    L.append('| bank | cue | layers |')
    L.append('|---|---|---|')
    for bank, cue, layers in inv['multilayer']:
        lay = '; '.join(f'{l["stem"]} ({l["vol"]:.3g}dB?, pan {l["pan"]:.3g})'
                        for l in layers)
        L.append(f'| {bank} | `{cue}` | {lay} |')
    L.append('')
    # Groups + sequences.
    L.append('## Per-bank groups and sequences')
    L.append('')
    L.append('| bank | RandomGroupSeq | members (sequence -> cue -> samples) |')
    L.append('|---|---|---|')
    for bank, gname, rows in inv['group_rows']:
        mem = '; '.join(f'{s} -> {c} -> {sm}' for s, c, sm in rows)
        L.append(f'| {bank} | `{gname}` | {mem} |')
    L.append('')
    L.append('| bank | SfxSeq | delay s | target cue |')
    L.append('|---|---|---|---|')
    for key, _rel in BANK_SOURCES:
        for name in sorted(banks[key]['seqs']):
            s = banks[key]['seqs'][name]
            L.append(f'| {key} | `{name}` | {s["delay"]:.3g} | `{s["target"]}` |')
    L.append('')
    # Crowd.
    L.append('## Crowd streams (world/*/streams)')
    L.append('')
    L.append('| venue | state | excitement | vol dB | pan raw | loop_ms | '
             'source | channels/rate | duration s | output id |')
    L.append('|---|---|---|---|---|---|---|---|---|---|')
    for r in cw:
        ch = '/'.join(str(c[0]) for c in r['chs'])
        vol = '-' if r['vol'] is None else f'{r["vol"]:.3g}'
        pan = '-' if r.get('pan') is None else f'{r["pan"]:.3g}'
        loop_ms = '-'
        if r.get('loop_ms'):
            loop_ms = f'{r["loop_ms"][0]}..{r["loop_ms"][1]}'
        L.append(f'| {r["venue"]} | {r["state"]} | {r["excitement"] or "-"} | '
                 f'{vol} | {pan} | {loop_ms} | `{r["src"]}` | {len(r["chs"])}ch {ch} | '
                 f'{fmt_dur(r["duration"])} | `{r["id"]}` |')
    L.append('')
    fest_stone = [r for r in cw if r['venue'] in ('fest', 'stone')]
    L.append('Note: `stone` reuses the fest crowd recordings (byte-identical '
             'VGS for intro/danger/poor/norm/good) with its own encore and '
             '`wingame`; both venues are decoded as separate predictable '
             'ids above.')
    L.append('')
    L.append('The venue dtb also carries a Peak volume for the shared '
             '`good` stream (Great/Peak are one file with two volumes) '
             'and a raw `pan` token plus (for `encore_outro`) a `loop_ms` '
             'seamless-loop window per stream. All three are recorded '
             'in `sfx_meta` (`CROWD_PEAK_DB_X10`, `CROWD_PAN_RAW`, '
             '`CROWD_LOOP_START_MS/END_MS`). The port applies the Peak '
             'volume as its own crowd state (same `good` file, Peak '
             'gain). For pan, the original CrowdAudio loader '
             '(FUN_00123c60/FUN_00123d08 in the EE decomp) reads the '
             'token as a float and calls SetPan(-token, channel 0) / '
             'SetPan(+token, channel 1) on the stereo stream — the same '
             'SetPan method the song-track code drives with -1/+1 for '
             'hard-left/hard-right channels — so the port clamps the '
             'token to [-1, 1] per channel (every disc token is >= 1, '
             'i.e. each stereo channel hard-panned to its own side = '
             'identity on the stereo recording).')
    peaks = [r for r in cw if r.get('peak_vol') is not None]
    if peaks:
        L.append('')
        L.append('Peak volumes for the `good` stream (venue dtb, same file '
                 'as Great): ' + ', '.join(
                     f'{r["venue"]} {r["peak_vol"]:.3g} dB' for r in peaks) + '.')
    L.append('')
    # Menu + backing.
    L.append('## Menu / credits streams (sfx/streams)')
    L.append('')
    L.append('| id | source | channels/rate | duration s | loop |')
    L.append('|---|---|---|---|---|')
    for r in inv['menu_streams']:
        ch = '/'.join(str(c[0]) for c in r['chs'])
        L.append(f'| `{r["id"]}` | `{r["src"]}` | {len(r["chs"])}ch {ch} | '
                 f'{fmt_dur(r["duration"])} | {r["loop"]} |')
    L.append('')
    L.append('## Tutorial backing tracks')
    L.append('')
    L.append('| id | source | channels/rate | duration s |')
    L.append('|---|---|---|---|')
    for r in inv['backing']:
        ch = '/'.join(str(c[0]) for c in r['chs'])
        L.append(f'| `{r["id"]}` | `{r["src"]}` | {len(r["chs"])}ch {ch} | '
                 f'{fmt_dur(r["duration"])} |')
    L.append('')
    # Tutorial VO.
    L.append('## Tutorial voice (tutorial_vo.dtb -> streams)')
    L.append('')
    L.append('| VO key | stream ids |')
    L.append('|---|---|')
    for key, sids in inv['vo']:
        miss = [s for s in sids if s not in tut.get('eng', {})]
        tail = f' (missing file: {", ".join(miss)})' if miss else ''
        L.append(f'| `{key}` | {", ".join(sids)}{tail} |')
    L.append('')
    L.append('## Tutorial stream inventory (eng ids; all languages share '
             'the stem set)')
    L.append('')
    L.append('| id | rate | duration s | eng source bytes | output |')
    L.append('|---|---|---|---|---|')
    for sid in inv['eng_ids']:
        r = tut['eng'][sid]
        L.append(f'| `{sid}` | {r["chs"][0][0]} | {fmt_dur(r["duration"])} | '
                 f'{r["size"]} | `tutorial/eng/{sid}.ogg` |')
    L.append('')
    # Unmapped.
    eng = set(inv['eng_ids'])
    vo_ids = {s for _k, v in inv['vo'] for s in v}
    L.append('## Unmapped / undecoded / caveats')
    L.append('')
    L.append(f'- Tutorial VO references `vgreat13` but no '
             f'`tutorial/streams/*/vgreat13.vgs` exists '
             f'(file `vgreat11` exists in all languages but is not '
             f'referenced by tutorial_vo.dtb: {sorted(eng - vo_ids)}). '
             '`VO_STREAM` uses the 65535 sentinel for it.')
    L.append('- `sfx_macros.dtb` `CLAP_SEQUENCE`/`claps`: no sample in '
             'the five config banks; the per-venue banks carry the '
             '`claps` RandomGroupSeq (clap1..6 -> clap_v<N>_* samples), '
             'decoded above. The macro plays them on beats while a '
             'player is in star mode (ui/gen/game.dtb `beat` handler).')
    empties = [f'{k}:{n}' for k in banks
               for n, s in sorted(banks[k]['seqs'].items()) if not s['target']]
    if empties:
        L.append('- SfxSeq entries with an empty target cue (no-ops, e.g. '
                 'the `mayhem` random group in song_default): ' +
                 ', '.join(empties) + '.')
    L.append('- Multi-sample Sfx cues listed above have no single-file '
             'alias; hosts must layer the sample files.')
    if inv['alias_conflicts']:
        L.append('- Cue alias conflicts (priority bank kept): ' +
                 '; '.join(f'{c} ({b}:{cue} -> {s})'
                           for c, b, cue, s, _why in inv['alias_conflicts']) + '.')
    if inv['unresolved']:
        L.append('- Unresolved cue samples: ' +
                 '; '.join(f'{b}:{c} -> {s}' for b, c, s in inv['unresolved']) + '.')
    diffs = sorted(s for s, r in samples.items() if r['hash_mismatch'])
    L.append(f'- Tutorial-bank copies whose ADPCM differs (re-quantised) '
             f'from the priority bank for {len(diffs)} stems: '
             f'{", ".join(diffs)}. Only the priority copy is decoded.')
    L.append('- `ui/eng/gen/locale.dtb` and the other locale dtbs contain '
             'text only (no audio file references). Song stems remain in '
             '`tools/build_audio.py` scope.')
    L.append('')
    L.append('## Rebuilding')
    L.append('')
    L.append('```sh')
    L.append('python3 tools/build_sfx_assets.py            # samples+crowd+streams+eng voice')
    L.append('python3 tools/build_sfx_assets.py --all-tutorial   # + deu/esl/fre/ita voice (625)')
    L.append('python3 tools/build_sfx_assets.py --limit 5 --force  # quick smoke subset')
    L.append('python3 tools/build_sfx_assets.py --meta-only        # regenerate meta+manifest only')
    L.append('```')
    L.append('')
    L.append('The builder finds `expanded/` via `--expanded`, `$GH2_EXPANDED`, '
             '`./expanded`, or by walking up from the repo root; compiles '
             '`tools/vgs2wav` with clang if missing; encodes with ffmpeg '
             '(libvorbis) falling back to oggenc; skips existing outputs '
             'unless `--force`. `tools/build_assets.sh` runs it after '
             '`build_audio.py` when an encoder is available.')
    L.append('')
    open(MANIFEST_PATH, 'w').write('\n'.join(L) + '\n')


# ---------------------------------------------------------------------------
def ensure_vgs2wav():
    exe = os.path.join(ROOT, 'tools/vgs2wav')
    src = exe + '.c'
    if os.path.exists(exe) and os.access(exe, os.X_OK):
        return exe
    r = subprocess.run(['clang', '-O3', '-o', exe, src, '-lm'],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f'failed to compile tools/vgs2wav.c: {r.stderr.strip()}')
    return exe


def encode_ogg(wav, out, channels, quality, rate=None):
    tmp = out + '.tmp.ogg'
    cmds = []
    if rate:
        cmds.append(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
                     '-i', wav, '-c:a', 'libvorbis', '-q:a', str(quality),
                     '-ar', str(rate), '-ac', str(channels), tmp])
    else:
        cmds.append(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
                     '-i', wav, '-c:a', 'libvorbis', '-q:a', str(quality),
                     '-ac', str(channels), tmp])
    cmds.append(['oggenc', '-Q', '-q', str(quality), '-o', tmp, wav])
    err = ''
    for cmd in cmds:
        if cmd[0] == 'ffmpeg' and not _have('ffmpeg'):
            continue
        if cmd[0] == 'oggenc' and not _have('oggenc'):
            continue
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and os.path.getsize(tmp) > 0:
            os.replace(tmp, out)
            return
        err = (r.stderr or '')[-500:]
    raise RuntimeError(f'vorbis encode failed for {out}: {err} '
                       '(install ffmpeg with libvorbis or oggenc)')


def _have(prog):
    return subprocess.run(['which', prog], capture_output=True).returncode == 0


def run_job(job, ctx):
    out = job['out']
    if not ctx['force'] and os.path.isfile(out) and os.path.getsize(out) > 200:
        return 'cached ' + job['label']
    os.makedirs(os.path.dirname(out), exist_ok=True)
    os.makedirs(TMPROOT, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TMPROOT) as td:
        if job['kind'] == 'sample':
            rec = job['rec']
            samples = decode_vag(rec['adpcm'], rec['samples'])
            wavp = os.path.join(td, 's.wav')
            with wave.open(wavp, 'wb') as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rec['rate'])
                w.writeframes(struct.pack(f'<{len(samples)}h', *samples))
            encode_ogg(wavp, out, 1, 4, rec['rate'])
        elif job['kind'] == 'vgs':
            bw = os.path.join(td, 'b.wav')
            gw = os.path.join(td, 'g.wav')
            # --guitar "" mixes every channel into the band stem.
            r = subprocess.run([ctx['vgs2wav'], job['src'], bw, gw,
                                '--guitar', ''],
                               capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(f'vgs2wav failed: {r.stderr[-400:]}')
            if job['channels'] == 1:
                # Downmix the stereo vgs2wav stem to mono WAV here so the
                # oggenc fallback (ffmpeg may lack libvorbis) also emits
                # mono, not dual-mono stereo.
                with wave.open(bw, 'rb') as w:
                    raw = w.readframes(w.getnframes())
                    rate = w.getframerate()
                vals = struct.unpack(f'<{len(raw) // 2}h', raw)
                mono = [(vals[i] + vals[i + 1]) // 2
                        for i in range(0, len(vals) - 1, 2)]
                with wave.open(bw, 'wb') as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    w.writeframes(struct.pack(f'<{len(mono)}h', *mono))
            encode_ogg(bw, out, job['channels'], job['quality'])
    return 'ok ' + job['label']


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--expanded', help='extracted PS2 disc tree (auto-found)')
    ap.add_argument('--out', default=OUT_DEFAULT, help='output dir (default port/web/data/sfx)')
    ap.add_argument('--force', action='store_true', help='re-encode existing outputs')
    ap.add_argument('--all-tutorial', action='store_true',
                    help='decode tutorial voice in all languages (625 files)')
    ap.add_argument('--tutorial-lang', help='comma list, e.g. eng,deu (default eng)')
    ap.add_argument('--no-tutorial', action='store_true', help='skip tutorial voice')
    ap.add_argument('--limit', type=int, default=0,
                    help='limit tutorial voice streams per language (0 = all)')
    ap.add_argument('--tutorial-limit', type=int, default=0,
                    help='alias for --limit')
    ap.add_argument('--no-streams', action='store_true',
                    help='skip world/sfx/tutorial-backing VGS streams')
    ap.add_argument('--no-backing', action='store_true',
                    help='skip tutorial/tutorial*.vgs backing tracks only')
    ap.add_argument('--jobs', type=int, default=4)
    ap.add_argument('--meta-only', action='store_true',
                    help='regenerate sfx_meta.blood + manifest, decode nothing')
    ap.add_argument('--no-meta', action='store_true',
                    help='decode only; do not rewrite meta/manifest')
    args = ap.parse_args()

    expanded = find_expanded(args.expanded)
    print(f'expanded: {expanded}', flush=True)
    inv = build_inventory(expanded)
    print(f"banks: {sum(len(b['samples']) for b in inv['banks'].values())} samples, "
          f"{len(inv['samples'])} unique; sfx ids {len(inv['sfx_list'])} "
          f"(+{len(inv['aliases'])} aliases); crowd {len(inv['crowd'])}; "
          f"tutorial eng {len(inv['eng_ids'])} ids x {len(inv['langs'])} langs",
          flush=True)
    if not args.no_meta:
        write_meta(inv)
        write_manifest(inv)
        print(f'wrote {META_PATH}\n      {MANIFEST_PATH}', flush=True)
    if args.meta_only:
        return

    limit = args.tutorial_limit or args.limit
    if args.no_tutorial:
        langs = []
    elif args.tutorial_lang:
        langs = [x.strip() for x in args.tutorial_lang.split(',') if x.strip()]
    elif args.all_tutorial:
        langs = list(inv['langs'])
    else:
        langs = ['eng'] if 'eng' in inv['tut'] else inv['langs'][:1]

    jobs, alias_jobs = [], []
    outdir = args.out
    os.makedirs(outdir, exist_ok=True)
    for e in inv['sfx_list']:
        out = os.path.join(outdir, e['file'])
        if e['kind'] == 'sample':
            rec = inv['samples'][e['sample']]
            jobs.append(dict(kind='sample', rec=rec, out=out, label=e['id']))
        elif e['kind'] == 'alias':
            alias_jobs.append(dict(out=out,
                                   src=os.path.join(outdir, e['sample'] + '.ogg'),
                                   label=e['id']))
        elif e['kind'] == 'vgs':
            rec = e['stream']
            if args.no_streams:
                continue
            if rec.get('category') == 'tutorial_backing' and args.no_backing:
                continue
            jobs.append(dict(kind='vgs', src=os.path.join(expanded, rec['src']),
                             out=out, label=e['id'], channels=2, quality=4))
    for lang in langs:
        files = sorted(inv['tut'].get(lang, {}).items())
        if limit:
            files = files[:limit]
        od = os.path.join(outdir, 'tutorial', lang)
        for sid, rec in files:
            jobs.append(dict(kind='vgs', src=os.path.join(expanded, rec['src']),
                             out=os.path.join(od, sid + '.ogg'),
                             label=f'tutorial/{lang}/{sid}', channels=1, quality=3))

    ctx = dict(force=args.force, vgs2wav=ensure_vgs2wav())
    print(f'decoding {len(jobs)} jobs (+{len(alias_jobs)} alias copies), '
          f'jobs={args.jobs}', flush=True)
    failed = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for res in ex.map(lambda j: _safe(j, ctx), jobs):
            print(res, flush=True)
            if res.startswith('FAIL'):
                failed += 1
    for aj in alias_jobs:
        if not args.force and os.path.isfile(aj['out']) and os.path.getsize(aj['out']) > 200:
            print('cached ' + aj['label'], flush=True)
        elif os.path.isfile(aj['src']):
            os.makedirs(os.path.dirname(aj['out']), exist_ok=True)
            with open(aj['src'], 'rb') as f:
                data = f.read()
            with open(aj['out'] + '.tmp', 'wb') as f:
                f.write(data)
            os.replace(aj['out'] + '.tmp', aj['out'])
            print('ok ' + aj['label'], flush=True)
        else:
            failed += 1
            print(f"FAIL {aj['label']}: source sample not decoded", flush=True)
    total = 0
    for dp, _dn, fn in os.walk(outdir):
        for f in fn:
            if f.endswith('.ogg'):
                total += os.path.getsize(os.path.join(dp, f))
    print(f'done: {len(jobs) + len(alias_jobs)} outputs, {total} bytes '
          f'under {outdir}, failures={failed}', flush=True)
    if failed:
        sys.exit(1)


def _safe(job, ctx):
    try:
        return run_job(job, ctx)
    except Exception as e:  # noqa: BLE001 - report per job, keep going
        return f'FAIL {job["label"]}: {e}'


if __name__ == '__main__':
    main()
