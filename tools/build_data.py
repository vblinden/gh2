#!/usr/bin/env python3
"""Build songs metadata (Blood source + JSON) and binary note charts from the extracted GH2 disc."""
import json, os, struct, sys, unicodedata
sys.path.insert(0, os.path.dirname(__file__))
import dtb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, 'expanded')
PORT = os.path.join(ROOT, 'port')

# Shorter notes have no sustain (the MIDI parser's note end: length < 0xa1).
SUSTAIN_MIN_TICKS = 161

def parse_meta():
    items = dtb.parse(open(os.path.join(EXP, 'config/gen/songs.dtb'), 'rb').read())
    songs = {}
    for it in items:
        if it[0] != 'parent':
            continue
        ch = it[1]
        key = ch[0][1]
        fields = {}
        for c in ch[1:]:
            if c[0] != 'parent':
                continue
            cc = c[1]
            k = cc[0][1]
            if k in ('name', 'artist', 'anim_tempo', 'caption'):
                fields[k] = cc[1][1]
            else:
                fields[k] = dtb.as_dict(('parent', cc[1:]))
        songs[key] = fields
    camp = dtb.parse(open(os.path.join(EXP, 'config/gen/campaign.dtb'), 'rb').read())[0]
    venues = []
    for c in camp[1][1:]:
        ch = c[1]
        venues.append((ch[0][1], [x[1] for x in ch[1:]]))
    return songs, venues

def ticks_to_ms_fn(track0_events):
    tempos = sorted([(t, us) for t, typ, us in track0_events if typ == 0x51])
    if not tempos:
        tempos = [(0, 500000)]
    if tempos[0][0] > 0:
        tempos.insert(0, (0, 500000))
    # Build segments (tick, ms_at_tick, us_per_quarter)
    segs = []
    ms = 0.0
    prev_tick = 0
    cur_tempo = tempos[0][1]
    for tick, us in tempos:
        if tick > prev_tick:
            ms += (tick - prev_tick) * cur_tempo / 480.0 / 1000.0
            prev_tick = tick
        cur_tempo = us
        if segs and segs[-1][0] == tick:
            segs[-1] = (tick, ms, us)
        else:
            segs.append((tick, ms, us))
    def conv(tick):
        # find last seg with tick <= target
        lo, hi = 0, len(segs) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if segs[mid][0] <= tick:
                lo = mid
            else:
                hi = mid - 1
        st, sms, us = segs[lo]
        return sms + (tick - st) * us / 480.0 / 1000.0
    return conv

def parse_track(data, pos):
    """Return (events, next_pos). Event: (tick, kind, ...)"""
    assert data[pos:pos+4] == b'MTrk', (pos, data[pos:pos+8])
    length = struct.unpack_from('>I', data, pos + 4)[0]
    end = pos + 8 + length
    p = pos + 8
    tick = 0
    status = 0
    events = []
    while p < end:
        delta = 0
        while True:
            c = data[p]; p += 1
            delta = (delta << 7) | (c & 0x7f)
            if not (c & 0x80):
                break
        tick += delta
        b = data[p]
        if b == 0xff:
            typ = data[p+1]
            p += 2
            ln = 0
            while True:
                c = data[p]; p += 1
                ln = (ln << 7) | (c & 0x7f)
                if not (c & 0x80):
                    break
            payload = data[p:p+ln]; p += ln
            if typ == 0x51:
                us = int.from_bytes(payload, 'big')
                events.append((tick, 0x51, us))
            elif typ == 0x03:
                events.append((tick, 'name', payload.decode('latin1')))
            elif typ == 0x01:
                events.append((tick, 'text', payload.decode('latin1')))
            elif typ == 0x58:
                events.append((tick, 'timesig', payload))
        elif b in (0xf0, 0xf7):
            p += 1
            ln = 0
            while True:
                c = data[p]; p += 1
                ln = (ln << 7) | (c & 0x7f)
                if not (c & 0x80):
                    break
            p += ln
        elif b & 0x80:
            status = b
            p += 1
            hi = status & 0xf0
            if hi in (0xc0, 0xd0):
                p += 1
            else:
                d1 = data[p]; d2 = data[p+1]; p += 2
                if hi == 0x90 and d2 > 0:
                    events.append((tick, 'on', d1, d2))
                elif hi == 0x80 or (hi == 0x90 and d2 == 0):
                    events.append((tick, 'off', d1, d2))
                elif hi == 0xb0:
                    events.append((tick, 'cc', d1, d2))
        else:
            hi = status & 0xf0
            if hi in (0xc0, 0xd0):
                p += 1
            else:
                d1 = data[p]; d2 = data[p+1]; p += 2
                if hi == 0x90 and d2 > 0:
                    events.append((tick, 'on', d1, d2))
                elif hi == 0x80 or (hi == 0x90 and d2 == 0):
                    events.append((tick, 'off', d1, d2))
                elif hi == 0xb0:
                    events.append((tick, 'cc', d1, d2))
    return events, end

def parse_midi(path):
    data = open(path, 'rb').read()
    assert data[:4] == b'MThd'
    hlen = struct.unpack_from('>I', data, 4)[0]
    fmt, ntr, div = struct.unpack_from('>HHH', data, 8)
    p = 8 + hlen
    tracks = []
    for _ in range(ntr):
        ev, p = parse_track(data, p)
        tracks.append(ev)
    tempo_events = tracks[0]
    conv = ticks_to_ms_fn(tempo_events)
    # Find PART GUITAR track
    target = None
    for ev in tracks:
        names = [e[1] for e in ev if e[0] == 0 and e[1] == 'name']
        # names is list of payload? fix extraction
        nm = None
        for e in ev:
            if len(e) >= 3 and e[1] == 'name':
                nm = e[2]; break
        if nm == 'PART GUITAR':
            target = ev; break
    if target is None:
        # fallback first track with note-ons in 60..100
        for ev in tracks:
            if any(e[1] == 'on' and 60 <= e[2] <= 100 for e in ev):
                target = ev; break
    if target is None:
        return None
    # Big notes (goal-practicepitch): midi_parsers.dtb defines
    # BIG_NOTE_MAPPING as pitch 110 -> event 110 for the
    # big_note_parser_guitar/bass/rhythm parsers on the PART GUITAR /
    # PART BASS / PART RHYTHM tracks. The original loads those pitch-110
    # note starts (in beats, tick/480) per player and fires
    # `blew_big_note` from the note-end path when an ended note's beat
    # falls inside [entry - 0.2, entry + 0.2) beats (FUN_00110cc0 +
    # FUN_00110e78). The port judges in ms, so each marker is emitted
    # with its tempo-converted window: (start_tick, start_ms,
    # win_lo_ms, win_hi_ms) where the wins are conv(tick -/+ 0.2 beats)
    # around conv(tick) (0.2 beats = 96 ticks at 480 tpb). Only the
    # PART GUITAR list is emitted (the port's playable track); max is
    # 29 markers/song (elephantbones), 19 songs have none.
    big_notes = []
    _active = {}
    for e in target:
        if e[1] == 'on' and e[2] == 110:
            _active.setdefault(e[2], []).append(e[0])
        elif e[1] == 'off' and e[2] == 110 and _active.get(e[2]):
            st = _active[e[2]].pop(0)
            ms = conv(st)
            lo = ms - conv(max(0, st - 96))
            hi = conv(st + 96) - ms
            big_notes.append((st, int(round(ms)), max(0, int(round(lo))), max(0, int(round(hi)))))
    big_notes.sort()
    # Practice sections: the EVENTS track carries `[section NAME]` text
    # markers (the original PracticeSectionProvider source). Emit the
    # sorted unique start times in ms; Blood filters to sections that
    # contain chart notes and derives ends from the next start.
    section_starts = []
    for ev in tracks:
        nm = None
        for e in ev:
            if len(e) >= 3 and e[1] == 'name':
                nm = e[2]
                break
        if nm != 'EVENTS':
            continue
        for e in ev:
            if e[1] == 'text' and e[2].strip().strip('[]').strip().startswith('section '):
                section_starts.append(e[0])
    section_starts = sorted(set(section_starts))
    section_starts_ms = [int(round(conv(t))) for t in section_starts]
    # pair note on/off
    active = {}
    paired = []
    for e in target:
        if e[1] == 'on':
            tick, pitch, vel = e[0], e[2], e[3]
            active.setdefault(pitch, []).append(tick)
        elif e[1] == 'off':
            tick, pitch = e[0], e[2]
            if pitch in active and active[pitch]:
                st = active[pitch].pop(0)
                paired.append((st, tick, pitch))
    # leftover actives not expected
    diffs = []
    bases = [(60, 67), (72, 79), (84, 91), (96, 103)]  # easy, medium, hard, expert
    for base, sp_note in bases:
        notes = []
        for st, en, pitch in paired:
            if base <= pitch <= base + 4:
                sm = conv(st); em = conv(en)
                if en - st < SUSTAIN_MIN_TICKS:
                    em = sm
                tail_ticks = 0
                if em > sm:
                    tail_ticks = max(0, min(65535, int((en - st) * 25.0 / 480.0 + 0.5)))
                notes.append([sm, em, pitch - base, tail_ticks])
        notes.sort(key=lambda x: (x[0], x[2]))
        # Notes are emitted in chart order; HOPO flags are now produced by the Blood port's
        # translation of beatmatcher parser (gh.orig.parser_note_is_hopo, 170 ms threshold)
        # inside gh.game.start_chart instead of being precomputed here.
        recs = []
        for sm, em, lane, tail_ticks in notes:
            recs.append((int(round(sm)), int(round(em)), lane, 0, tail_ticks))
        # star power phrases
        sps = []
        act = []
        for st, en, pitch in paired:
            if pitch == sp_note:
                sm = conv(st); em = conv(en)
                if em > sm:
                    sps.append((int(round(sm)), int(round(em))))
        sps.sort()
        diffs.append((recs, sps))
    return diffs, big_notes, section_starts_ms

def ascii_display(s):
    s = s.replace('\u2019', "'").replace('\u2018', "'").replace('\u201c', '"').replace('\u201d', '"').replace('\u2013', '-').replace('\u2014', '-').replace('\u2026', '...')
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')

def band_bits(band):
    """songs.dtb `band`: a song without one has the full default band."""
    if not band:
        return 7
    names = band if isinstance(band, list) else [band]
    names = [str(n) for n in names]
    return sum(bit for bit, part in ((1, 'singer'), (2, 'bass'), (4, 'drummer')) if any(part in n for n in names))


def main():
    songs, venues = parse_meta()
    career_ids = [sid for _, ids in venues for sid in ids]
    def has_song(sid):
        v = songs.get(sid)
        if not v: return False
        midi = v.get('song', {}).get('midi_file', '')
        return os.path.exists(os.path.join(EXP, midi))
    career = [sid for sid in career_ids if has_song(sid)]
    # Tutorial backing songs (tutorial102..206 in songs.dtb) are NOT
    # setlist songs: tools/build_tutorial_data.py appends their charts
    # to charts.bin after these 64 and decodes their stems separately.
    # Excluding them here keeps songs_meta at the 64 regular songs.
    bonus = [sid for sid in songs.keys() if has_song(sid) and sid not in career and not sid.startswith('tutorial')]
    ordered = career + bonus
    print('career', len(career), 'bonus', len(bonus), 'total', len(ordered))
    os.makedirs(os.path.join(PORT, 'src'), exist_ok=True)
    os.makedirs(os.path.join(PORT, 'data'), exist_ok=True)

    # audio path check & logo map
    logos = {}
    logo_dir = os.path.join(EXP, 'ui/image/og')
    if os.path.isdir(logo_dir):
        for fn in sorted(os.listdir(logo_dir)):
            if fn.startswith('us_logo_') and fn.endswith('_keep.png'):
                logos[fn[len('us_logo_'):-len('_keep.png')]] = True

    # Parse all charts and write charts.bin
    chart_blob = bytearray()
    index = []
    max_notes = 0
    for idx, sid in enumerate(ordered):
        v = songs[sid]
        midi_rel = v['song']['midi_file']
        midi_path = os.path.join(EXP, midi_rel)
        parsed = parse_midi(midi_path)
        if parsed is None:
            print('WARN no chart', sid); diffs, big_notes, section_starts_ms = [([],[]) for _ in range(4)], [], []
        else:
            diffs, big_notes, section_starts_ms = parsed
        for d, (notes, sps) in enumerate(diffs):
            max_notes = max(max_notes, len(notes))
            off = len(chart_blob)
            for sm, em, lane, flags, tail_ticks in notes:
                chart_blob += struct.pack('<IIBBHHH', sm, em, lane, flags, tail_ticks, 0, 0)
            chart_blob += struct.pack('<I', len(sps))
            for sm, em in sps:
                chart_blob += struct.pack('<II', sm, em)
            # Trailing per-diff blocks (goal-practicepitch), read by
            # gh.game.start_chart / gh.ui_practice.refresh_sections with
            # bounds checks (older charts.bin without them loads empty):
            #   u32 big_note_count, count * (tick, start_ms, win_lo_ms,
            #   win_hi_ms)  -- PART GUITAR pitch-110 markers (see above)
            #   u32 section_count, count * start_ms -- EVENTS [section]
            chart_blob += struct.pack('<I', len(big_notes))
            for tick, ms, lo, hi in big_notes:
                chart_blob += struct.pack('<IIII', tick, ms, lo, hi)
            chart_blob += struct.pack('<I', len(section_starts_ms))
            for ms in section_starts_ms:
                chart_blob += struct.pack('<I', ms)
            index.append((off, len(notes), len(sps)))
    print('max notes', max_notes, 'charts bytes', len(chart_blob))
    out = bytearray()
    out += b'GHCH' + struct.pack('<III', 1, len(ordered), len(index))
    for off, nn, ns in index:
        out += struct.pack('<III', off, nn, ns)
    out += chart_blob
    open(os.path.join(PORT, 'assets/charts.bin'), 'wb').write(out)
    os.makedirs(os.path.join(PORT, 'web/data'), exist_ok=True)
    open(os.path.join(PORT, 'web/data/charts.bin'), 'wb').write(out)
    print('wrote charts.bin', len(out))

    # songs.json + manifest
    meta = []
    for idx, sid in enumerate(ordered):
        v = songs[sid]
        s = v['song']
        tracks = s.get('tracks', {})
        guitar = tracks.get('guitar', [2, 3])
        if isinstance(guitar, int): guitar = [guitar]
        audio = os.path.join(EXP, 'songs', sid, sid + '.vgs')
        if not os.path.exists(audio):
            audio = os.path.join(EXP, 'songs', sid, sid + '_sp.vgs')
        if not os.path.exists(audio):
            print('MISSING AUDIO', sid)
        prev = v.get('preview', [0, 0])
        venue_key = next((vn for vn, ids in venues if sid in ids), '')
        if not venue_key:
            venue_key = (v.get('quickplay', {}) or {}).get('venue', 'battle')
        if isinstance(venue_key, dict) or not isinstance(venue_key, str):
            venue_key = 'battle'
        venue_order = [vn for vn, _ in venues]
        venue_ix = venue_order.index(venue_key) if venue_key in venue_order else 0
        entry = {
            'index': idx, 'id': sid, 'title': ascii_display(v.get('name', sid)), 'artist': ascii_display(v.get('artist', '')),
            'band': band_bits(v.get('band')),
            'performed': int(v.get('caption') == 'performed_by'),
            'career': sid in career, 'venue': venue_key, 'venue_idx': venue_ix,
            'guitar_channels': guitar, 'vols': s.get('vols', []), 'pans': s.get('pans', []),
            'audio_src': os.path.relpath(audio, ROOT) if os.path.exists(audio) else '',
            'logo': sid if sid in logos else '',
            'preview_start': prev[0] if isinstance(prev, list) and len(prev) > 0 else 0,
            'preview_end': prev[1] if isinstance(prev, list) and len(prev) > 1 else 0,
        }
        meta.append(entry)
    json.dump({'songs': meta, 'venues': [v for v, _ in venues], 'max_notes': max_notes}, open(os.path.join(PORT, 'data/songs.json'), 'w'), indent=1)

    # generated Blood metadata
    def esc(s): return s.replace('\\', '\\\\').replace('"', '\\"')
    lines = ['namespace songs', '']
    lines.append(f'pub const COUNT: u64 = {len(ordered)}u64')
    lines.append(f'pub const CAREER_COUNT: u64 = {len(career)}u64')
    lines.append(f'pub const MAX_NOTES: u64 = {((max_notes + 255)//256)*256}u64')
    def str_arr(name, vals):
        lines.append(f'pub const {name}: [str; {len(vals)}] = [')
        for s in vals:
            lines.append(f'    "{esc(s)}"')
        lines.append(']')
    str_arr('IDS', [m['id'] for m in meta])
    str_arr('TITLES', [m['title'] for m in meta])
    str_arr('ARTISTS', [m['artist'] for m in meta])
    lines.append('/// 1 = the original recording ("as performed by"), 0 = a cover.')
    lines.append('pub const PERFORMED: [u8; %d] = [%s]' % (len(meta), ', '.join('%du8' % m['performed'] for m in meta)))
    lines.append('/// Who is on stage besides the guitarist: 1 singer, 2 bassist, 4 drummer.')
    lines.append('pub const BAND: [u8; %d] = [%s]' % (len(meta), ', '.join('%du8' % m['band'] for m in meta)))
    str_arr('VENUES', [vn for vn, _ in venues])
    # logo mapping: assign index to unique logo ids existing
    logo_ids = [m['logo'] for m in meta]
    logo_names = sorted(set(x for x in logo_ids if x))
    logo_index = {x: i for i, x in enumerate(logo_names)}
    str_arr('LOGO_IDS', logo_names)
    lines.append(f'pub const LOGO_OF: [u16; {len(meta)}] = [')
    for m in meta:
        lines.append(f'    {logo_index.get(m["logo"], 65535)},')
    lines.append(']')
    lines.append(f'pub const PREVIEW_START: [u32; {len(meta)}] = [')
    lines.append('    ' + ', '.join(f'{m["preview_start"]}u32' for m in meta))
    lines.append(']')
    lines.append(f'pub const PREVIEW_END: [u32; {len(meta)}] = [')
    lines.append('    ' + ', '.join(f'{m["preview_end"]}u32' for m in meta))
    lines.append(']')
    lines.append(f'pub const CAREER: [u16; {len(career)}] = [')
    lines.append('    ' + ', '.join(f'{ordered.index(sid)}u16' for sid in career))
    lines.append(']')
    lines.append(f'pub const BONUS: [u16; {len(bonus)}] = [')
    lines.append('    ' + ', '.join(f'{ordered.index(sid)}u16' for sid in bonus))
    lines.append(']')
    lines.append(f'pub const VENUE_OF: [u8; {len(meta)}] = [')
    lines.append('    ' + ', '.join(f'{m["venue_idx"]}u8' for m in meta))
    lines.append(']')
    open(os.path.join(PORT, 'src/songs_meta.blood'), 'w').write('\n'.join(lines) + '\n')
    # web manifest for JS audio
    manifest = {
        'songs': [{'id': m['id'], 'title': m['title'], 'artist': m['artist'],
                   'preview_start': m['preview_start'], 'preview_end': m['preview_end']} for m in meta],
        'max_notes': max_notes,
    }
    os.makedirs(os.path.join(PORT, 'web/data'), exist_ok=True)
    json.dump(manifest, open(os.path.join(PORT, 'web/data/songs.json'), 'w'), indent=1)
    print('wrote songs_meta.blood and songs.json; logos', len(logo_names))
    # C header for the native host
    os.makedirs(os.path.join(PORT, 'native'), exist_ok=True)
    h = ['#ifndef GH2_SONG_DATA_H', '#define GH2_SONG_DATA_H', f'#define GH2_SONG_COUNT {len(ordered)}']
    h.append('static const char *SONG_IDS[GH2_SONG_COUNT] = {')
    h.append('    ' + ', '.join('"' + m['id'] + '"' for m in meta))
    h.append('};')
    h.append('static const unsigned int SONG_PREVIEW_START[GH2_SONG_COUNT] = {')
    h.append('    ' + ', '.join(str(m['preview_start']) for m in meta))
    h.append('};')
    h.append('static const unsigned int SONG_PREVIEW_END[GH2_SONG_COUNT] = {')
    h.append('    ' + ', '.join(str(m['preview_end']) for m in meta))
    h.append('};')
    h.append('#endif')
    open(os.path.join(PORT, 'native/song_data.h'), 'w').write('\n'.join(h) + '\n')

if __name__ == '__main__':
    main()
