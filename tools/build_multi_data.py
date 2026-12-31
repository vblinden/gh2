#!/usr/bin/env python3
"""Build per-part multiplayer charts (multi_charts.bin) + Blood metadata.

Original GH2 multiplayer does NOT give both players the same chart:

* Co-op (modes.dtb multi_coop, song_block=song_coop): player 1 plays the
  lead-guitar part and player 2 plays the *other* authored part of the
  song.  Songs whose `song_coop` block (or, for gemini, whose main `song`
  block) declares a `rhythm` track use PART RHYTHM for player 2 and the
  authored PART GUITAR COOP lead for player 1 where that track exists
  (15 songs; trogdor has song_coop but no COOP track, so player 1 falls
  back to PART GUITAR).  Every other song declares `bass`, so player 2
  plays PART BASS ("This bass is now available in Cooperative Mode",
  locale.dtb) and player 1 plays PART GUITAR.  Net over the 64 songs:
  P1 coop-lead x15 / lead x49, P2 rhythm x17 / bass x47, no fallbacks.

* Face-Off (modes.dtb multi_vs, separate_parts=TRUE): the two players
  share the lead chart split by the authored *player-slot marker notes*
  in PART GUITAR (pitches difficulty_base+9 and difficulty_base+10;
  the beatmatcher watcher defaults player_slot=9 and FUN_002468f8 sets
  record flag bits 0/1 while those markers are active, gated on
  separate_parts + >1 player).  A note/phrase at time t belongs to
  player 1 when the base+9 marker is active at t, player 2 when the
  base+10 marker is active at t, and BOTH players (unison) when both
  markers overlap; the 8 notes in the shipped set with neither marker
  active (marker-boundary rounding) carry the most recent marker
  forward.  midi_parsers.dtb confirms the split output tracks:
  player0 uses "PART GUITAR VS1", player1 "PART GUITAR VS2" in
  multiplayer_vs.  No VS1/VS2 tracks and no song_vs songs.dtb blocks
  exist in the shipped MIDIs, so this marker split is the engine's
  data.  (The earlier [section]-parity approximation had no engine
  evidence: [section] markers feed the practice-section provider,
  FUN_0011d560/FUN_0011d850.)  The derived FACEOFF_P1 / FACEOFF_P2
  slots are pre-split per difficulty using that difficulty's markers,
  so each player still picks their own difficulty.  FO_MARKER_*
  metadata carries the expert-marker active-player segments for the
  HUD waiting dim (owner 0 = P1 only, 1 = P2 only, 2 = both/unison).

* Pro Face-Off (modes.dtb multi_fo, separate_parts=FALSE): note-for-note
  on the identical lead chart (both players use the LEAD slot, each at
  their own difficulty).  Star power is disabled in the port's existing
  rule (multi_star_disabled_mode in game.blood).

Slots in multi_charts.bin (per song, per difficulty 0..3, same 16-byte
note records + [u32 sp_count][sp pairs] layout as charts.bin):
  0 LEAD          PART GUITAR
  1 COOP_LEAD     PART GUITAR COOP, else LEAD (flagged fallback)
  2 RHYTHM        PART RHYTHM, else PART BASS, else LEAD (flagged)
  3 BASS          PART BASS, else PART RHYTHM, else LEAD (flagged)
  4 FACEOFF_P1    LEAD notes/phrases with the P1 marker active
  5 FACEOFF_P2    LEAD notes/phrases with the P2 marker active

Header: 'GHMU', u32 version=1, u32 song_count, u32 slot_count, then
index_count = song_count*6*4 entries of <IIII (offset, notes, sps,
source_flag), offsets relative to the start of the multi blob.  The
hosts pass charts.bin || multi_charts.bin as one buffer; game.blood
locates the blob right after the GHCH chart section (computed from the
GHCH index), so no host-side offset bookkeeping is needed.

Also emits port/src/multi_meta.blood (namespace multi_meta): per-song
co-op part assignment, coop_max_scores.dtb maxima (weighted in Blood
when the two co-op difficulties differ), Face-Off marker segments,
and the character/guitar catalogs from ui.dtb / guitars.dtb.
"""
import bisect
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dtb
from build_data import parse_meta, parse_track, ticks_to_ms_fn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, 'expanded')
PORT = os.path.join(ROOT, 'port')

BASES = [(60, 67), (72, 79), (84, 91), (96, 103)]  # easy, medium, hard, expert
SLOT_LEAD, SLOT_COOP_LEAD, SLOT_RHYTHM, SLOT_BASS, SLOT_FO_P1, SLOT_FO_P2 = range(6)
SRC_EXACT, SRC_FROM_LEAD, SRC_FROM_BASS, SRC_FROM_RHYTHM, SRC_FACEOFF = 0, 1, 2, 3, 4


SUSTAIN_MIN_TICKS = 161  # as in build_data.py

def ordered_songs(songs, venues):
    career_ids = [sid for _, ids in venues for sid in ids]

    def has_song(sid):
        v = songs.get(sid)
        if not v:
            return False
        return os.path.exists(os.path.join(EXP, v.get('song', {}).get('midi_file', '')))

    career = [sid for sid in career_ids if has_song(sid)]
    bonus = [sid for sid in songs.keys() if has_song(sid) and sid not in career]
    return career + bonus


def paired_notes(events):
    active = {}
    paired = []
    for e in events:
        if e[1] == 'on':
            active.setdefault(e[2], []).append(e[0])
        elif e[1] == 'off':
            if e[2] in active and active[e[2]]:
                paired.append((active[e[2]].pop(0), e[0], e[2]))
    return paired


def extract_diff(paired, conv, diff):
    """(notes, sps) for one difficulty, mirroring build_data.parse_midi."""
    base, sp_note = BASES[diff]
    notes = []
    for st, en, pitch in paired:
        if base <= pitch <= base + 4:
            sm = conv(st)
            em = conv(en)
            if en - st < SUSTAIN_MIN_TICKS:
                em = sm
            tail_ticks = 0
            if em > sm:
                tail_ticks = max(0, min(65535, int((en - st) * 25.0 / 480.0 + 0.5)))
            notes.append((int(round(sm)), int(round(em)), pitch - base, 0, tail_ticks))
    notes.sort(key=lambda x: (x[0], x[2]))
    sps = sorted((int(round(conv(st))), int(round(conv(en))))
                 for st, en, pitch in paired if pitch == sp_note and conv(en) > conv(st))
    return notes, sps


def marker_spans(paired, base):
    """Player-slot marker spans (start_tick, end_tick, bit) for one
    difficulty: pitch base+9 -> bit 0 (player 1), base+10 -> bit 1
    (player 2).  Only PART GUITAR carries these pitches (verified
    across all 64 shipped MIDIs); they cover essentially every lead
    note (8 exceptions disc-wide, at marker boundaries)."""
    spans = []
    for st, en, pitch in paired:
        if pitch == base + 9:
            spans.append((st, en, 0))
        elif pitch == base + 10:
            spans.append((st, en, 1))
    return spans


def marker_bits_at(spans, onsets, tick):
    """Active marker bits at `tick`; carry the most recent marker
    onset forward when neither marker is active (boundary notes)."""
    bits = 0
    for st, en, bit in spans:
        if st <= tick < en:
            bits |= 1 << bit
    if bits:
        return bits
    i = bisect.bisect_right(onsets, (tick, 2)) - 1
    if i >= 0:
        return 1 << onsets[i][1]
    return 1  # before the first marker: player 1 (first-turn default)


def walk_strings(x, out):
    if isinstance(x, tuple):
        if x and x[0] == 'str':
            out.append(x[1])
        for c in x[1:]:
            walk_strings(c, out)
    elif isinstance(x, list):
        for c in x:
            walk_strings(c, out)


def named_list(items, name):
    """ui.dtb symbol lists: ('str', name) followed by a parent of strs."""
    out = []
    for i, it in enumerate(items):
        if it == ('str', name) and i + 1 < len(items):
            strs = []
            walk_strings(items[i + 1], strs)
            return strs
    return out


def coop_max_scores():
    items = dtb.parse(open(os.path.join(EXP, 'config/gen/coop_max_scores.dtb'), 'rb').read())
    out = {}
    for it in items:
        if not (isinstance(it, tuple) and it[0] == 'parent'):
            continue
        ch = it[1]
        sid = ch[0][1]
        vals = []
        for c in ch[1:]:
            if isinstance(c, tuple) and c[0] == 'int':
                vals.append(c[1])
            elif isinstance(c, tuple) and c[0] == 'parent':
                vals.extend(x[1] for x in c[1] if isinstance(x, tuple) and x[0] == 'int')
        if len(vals) == 4:
            out[sid] = vals
    return out


def guitar_catalogs():
    items = dtb.parse(open(os.path.join(EXP, 'config/gen/guitars.dtb'), 'rb').read())
    guitars, basses = [], []
    for it in items:
        if not (isinstance(it, tuple) and it[0] == 'parent'):
            continue
        ch = it[1]
        gid = ch[0][1]
        typ = None
        has_require = False
        for c in ch[1:]:
            if isinstance(c, tuple) and c[0] == 'parent':
                cc = c[1]
                if cc and cc[0] == ('str', 'type'):
                    typ = cc[1][1]
                if cc and cc[0] == ('str', 'require'):
                    has_require = True
        if typ == 'guitar' and not has_require:
            guitars.append(gid)
        elif typ == 'bass':
            basses.append(gid)
    return guitars, basses


def main():
    songs, venues = parse_meta()
    # The multi index is keyed by the canonical in-game song order (the
    # charts.bin order).  songs.dtb also carries tutorial/budget entries
    # that are not shipped songs, so prefer the songs_meta.blood IDS
    # table (generated by build_data.py) when present.
    ordered = None
    meta_path = os.path.join(PORT, 'src/songs_meta.blood')
    if os.path.exists(meta_path):
        text = open(meta_path).read()
        import re
        m = re.search(r'pub const IDS: \[str; \d+\] = \[(.*?)\]', text, re.S)
        if m:
            ids = re.findall(r'"([^"]+)"', m.group(1))
            if ids and all(sid in songs for sid in ids):
                ordered = ids
    if ordered is None:
        ordered = [sid for sid in ordered_songs(songs, venues)
                   if not sid.startswith(('tutorial', 'budget_'))]
    print('songs', len(ordered))
    assert len(ordered) == 64, len(ordered)

    max_scores = coop_max_scores()
    blob = bytearray()
    index = []  # (off, nn, ns, flag)
    coop_p1, coop_p2 = [], []
    present = []  # per song [coop_lead, rhythm, bass] presence flags
    fo_offsets = [0]
    fo_starts, fo_owners = [], []
    coop_max = []
    summary = {'coop_lead_track': 0, 'rhythm_track': 0, 'bass_track': 0,
               'p1_coop_lead': 0, 'p2_rhythm': 0, 'p2_bass': 0, 'fallbacks': 0}

    for sid in ordered:
        v = songs[sid]
        midi_path = os.path.join(EXP, v['song']['midi_file'])
        data = open(midi_path, 'rb').read()
        fmt, ntr, div = struct.unpack_from('>HHH', data, 8)
        p = 8 + struct.unpack_from('>I', data, 4)[0]
        by_name = {}
        for _ in range(ntr):
            ev, p = parse_track(data, p)
            nm = next((e[2] for e in ev if e[1] == 'name'), None)
            if nm:
                by_name[nm] = ev
        conv = ticks_to_ms_fn(by_name.get(next(iter(by_name)), []))
        # Tempo map lives on track 0; parse_track order preserved above,
        # but ticks_to_ms_fn needs track-0 events: re-derive from first track.
        # (by_name preserves insertion order = track order; track 0 is the
        # conductor track named after the song.)
        paired = {nm: paired_notes(ev) for nm, ev in by_name.items()}

        lead_ev = by_name.get('PART GUITAR')
        if lead_ev is None:  # build_data fallback: first track with notes 60..100
            for nm, ev in by_name.items():
                if any(e[1] == 'on' and 60 <= e[2] <= 100 for e in ev):
                    lead_ev = ev
                    break

        def slot_events(want, fallbacks):
            if want in paired:
                return paired[want], SRC_EXACT
            for fb_name, flag in fallbacks:
                if fb_name in paired:
                    return paired[fb_name], flag
            return paired_notes(lead_ev), SRC_FROM_LEAD

        slot_defs = [
            slot_events('PART GUITAR', []),
            slot_events('PART GUITAR COOP', [('PART GUITAR', SRC_FROM_LEAD)]),
            slot_events('PART RHYTHM', [('PART BASS', SRC_FROM_BASS), ('PART GUITAR', SRC_FROM_LEAD)]),
            slot_events('PART BASS', [('PART RHYTHM', SRC_FROM_RHYTHM), ('PART GUITAR', SRC_FROM_LEAD)]),
        ]
        has_coop_lead = 'PART GUITAR COOP' in paired
        has_rhythm = 'PART RHYTHM' in paired
        has_bass = 'PART BASS' in paired
        present.append((has_coop_lead, has_rhythm, has_bass))
        if has_coop_lead:
            summary['coop_lead_track'] += 1
        if has_rhythm:
            summary['rhythm_track'] += 1
        if has_bass:
            summary['bass_track'] += 1

        # Co-op assignment from the song block track keys (see docstring).
        coop_block = v.get('song_coop') if isinstance(v.get('song_coop'), dict) else None
        block = coop_block or v.get('song') or {}
        tracks = block.get('tracks') or {}
        if 'rhythm' in tracks:
            p2_slot = SLOT_RHYTHM
            p1_slot = SLOT_COOP_LEAD if (coop_block and has_coop_lead) else SLOT_LEAD
        elif 'bass' in tracks:
            p1_slot, p2_slot = SLOT_LEAD, SLOT_BASS
        elif has_rhythm:
            p1_slot, p2_slot = SLOT_LEAD, SLOT_RHYTHM
        else:
            p1_slot, p2_slot = SLOT_LEAD, SLOT_BASS
        coop_p1.append(p1_slot)
        coop_p2.append(p2_slot)
        summary['p1_coop_lead' if p1_slot == SLOT_COOP_LEAD else 'p1_coop_lead'] += 0
        if p1_slot == SLOT_COOP_LEAD:
            summary['p1_coop_lead'] += 1
        summary['p2_rhythm' if p2_slot == SLOT_RHYTHM else 'p2_bass'] += 1
        coop_max.extend(max_scores.get(sid, [0, 0, 0, 0]))

        # Face-Off marker segments for the HUD (expert markers; fall
        # back to easy when a song somehow lacks expert markers).
        # Segments break at every expert marker start/end; the owner
        # is the active-bits state (0=P1 only, 1=P2 only, 2=both),
        # carried forward across neither-marker gaps, merged when
        # consecutive boundaries keep the same owner.
        lead_paired = paired_notes(lead_ev)
        hud_spans = marker_spans(lead_paired, BASES[3][0])
        if not hud_spans:
            hud_spans = marker_spans(lead_paired, BASES[0][0])
        hud_bounds = sorted({t for st, en, _b in hud_spans for t in (st, en)})
        hud_onsets = sorted((st, bit) for st, _en, bit in hud_spans)
        prev_owner = None
        for bt in hud_bounds:
            bits = marker_bits_at(hud_spans, hud_onsets, bt)
            owner = 0 if bits == 1 else 1 if bits == 2 else 2
            if owner == prev_owner:
                continue
            prev_owner = owner
            fo_starts.append(int(round(conv(bt))))
            fo_owners.append(owner)
        fo_offsets.append(len(fo_starts))

        # Extract every slot x difficulty.  Fallback slots share the
        # source slot's extracted lists so their blobs are written once
        # and the index entries simply alias the same offset.
        extracted = []
        written = {}  # id(slot_diffs) -> [(off, nn, ns, flag) x4]
        for pr, flag in slot_defs:
            diffs = [extract_diff(pr, conv, d) for d in range(4)]
            key = id(pr)
            if key in written:
                extracted.append((diffs, flag, written[key]))
            else:
                entries = []
                for notes, sps in diffs:
                    off = len(blob)
                    for sm, em, lane, fl, tt in notes:
                        blob += struct.pack('<IIBBHHH', sm, em, lane, fl, tt, 0, 0)
                    blob += struct.pack('<I', len(sps))
                    for sm, em in sps:
                        blob += struct.pack('<II', sm, em)
                    entries.append((off, len(notes), len(sps), flag))
                written[key] = entries
                extracted.append((diffs, flag, entries))
        # Face-Off derived slots from LEAD per difficulty, split by
        # that difficulty's player-slot markers at the note/phrase
        # start tick (unison notes land in both slots).
        fo = [[], []]
        for d in range(4):
            notes, sps = extracted[SLOT_LEAD][0][d]
            base_pitches = BASES[d][0]
            spans = marker_spans(lead_paired, base_pitches)
            onsets = sorted((st, bit) for st, _en, bit in spans)
            # Note start ticks in extracted order (notes sorted by
            # (start_ms, lane); recover ticks by rounding conv()).
            note_ticks = sorted(
                (st for st, _en, pitch in lead_paired
                 if base_pitches <= pitch <= base_pitches + 4),
                key=lambda t: int(round(conv(t))))
            # Phrases: tick-sorted SP-note starts zip 1:1 with the
            # ms-sorted sps list from extract_diff (same filter).
            sp_note = BASES[d][1]
            phrase_ticks = [st for st, en, pitch in sorted(lead_paired)
                            if pitch == sp_note and conv(en) > conv(st)]
            assert len(phrase_ticks) == len(sps), (sid, d, len(phrase_ticks), len(sps))
            assert len(note_ticks) == len(notes), (sid, d, len(note_ticks), len(notes))
            # notes may share a start ms across lanes; tick order
            # within one ms is irrelevant (same marker bits).
            note_bits = [marker_bits_at(spans, onsets, t) for t in note_ticks]
            phrase_bits = [marker_bits_at(spans, onsets, t) for t in phrase_ticks]
            for side in (0, 1):
                n2 = [n for n, b in zip(notes, note_bits) if b & (1 << side)]
                s2 = [s for s, b in zip(sps, phrase_bits) if b & (1 << side)]
                fo[side].append((n2, s2))
            summary['fo_unison_notes'] = summary.get('fo_unison_notes', 0) + sum(1 for b in note_bits if b == 3)
            summary['fo_carry_notes'] = summary.get('fo_carry_notes', 0) + sum(
                1 for t, b in zip(note_ticks, note_bits)
                if not any(st <= t < en for st, en, _bit in spans))
        extracted.append((fo[0], SRC_FACEOFF, None))
        extracted.append((fo[1], SRC_FACEOFF, None))

        for slot_diffs, flag, entries in extracted:
            if entries is not None:
                if flag != SRC_EXACT:
                    summary['fallbacks'] += 1
                index.extend(entries)
                continue
            for notes, sps in slot_diffs:
                off = len(blob)
                for sm, em, lane, fl, tt in notes:
                    blob += struct.pack('<IIBBHHH', sm, em, lane, fl, tt, 0, 0)
                blob += struct.pack('<I', len(sps))
                for sm, em in sps:
                    blob += struct.pack('<II', sm, em)
                index.append((off, len(notes), len(sps), flag))

    header = b'GHMU' + struct.pack('<III', 1, len(ordered), 6)
    out = bytearray(header)
    for off, nn, ns, flag in index:
        out += struct.pack('<IIII', off, nn, ns, flag)
    # Blob offsets are relative to the multi-blob start (header+index).
    base = len(out)
    blob_start = len(out)
    out += blob
    # Patch offsets to be blob-relative already (they are, from blob start);
    # readers add the multi-blob base + header/index size.
    _ = base
    assert len(out) <= 0x7fffffff

    os.makedirs(os.path.join(PORT, 'assets'), exist_ok=True)
    os.makedirs(os.path.join(PORT, 'web/data'), exist_ok=True)
    for dest in ('assets/multi_charts.bin', 'web/data/multi_charts.bin'):
        open(os.path.join(PORT, dest), 'wb').write(out)
    print('multi_charts.bin bytes', len(out), 'index entries', len(index), summary)

    # ---- Blood metadata ----
    ui_items = dtb.parse(open(os.path.join(EXP, 'ui/gen/ui.dtb'), 'rb').read())
    characters = named_list(ui_items, 'CHARACTERS')
    load_characters = named_list(ui_items, 'LOAD_CHARACTERS')
    for extra in ('funk1', 'grim'):
        if extra not in characters and any(s.startswith(extra) for s in load_characters):
            characters.append(extra)
    guitars, bass_guitars = guitar_catalogs()
    print('characters', characters)
    print('guitars', len(guitars), 'bass guitars', len(bass_guitars))

    def esc(s):
        return s.replace('\\', '\\\\').replace('"', '\\"')

    lines = ['namespace multi_meta', '']
    lines.append('// Generated by tools/build_multi_data.py from the song MIDIs,')
    lines.append('// songs.dtb song_coop blocks, coop_max_scores.dtb, ui.dtb')
    lines.append('// CHARACTERS/LOAD_CHARACTERS and guitars.dtb. Do not edit.')
    lines.append(f'pub const SONG_COUNT: u64 = {len(ordered)}u64')
    lines.append('pub const SLOT_COUNT: u64 = 6u64')
    lines.append('pub const PART_LEAD: u8 = 0u8')
    lines.append('pub const PART_COOP_LEAD: u8 = 1u8')
    lines.append('pub const PART_RHYTHM: u8 = 2u8')
    lines.append('pub const PART_BASS: u8 = 3u8')
    lines.append('pub const PART_FACEOFF_P1: u8 = 4u8')
    lines.append('pub const PART_FACEOFF_P2: u8 = 5u8')

    def u8_arr(name, vals):
        lines.append(f'pub const {name}: [u8; {len(vals)}] = [')
        for i in range(0, len(vals), 16):
            lines.append('    ' + ', '.join(f'{x}u8' for x in vals[i:i + 16]) + ',')
        lines.append(']')

    def u32_arr(name, vals):
        lines.append(f'pub const {name}: [u32; {len(vals)}] = [')
        for i in range(0, len(vals), 16):
            lines.append('    ' + ', '.join(f'{x}u32' for x in vals[i:i + 16]) + ',')
        lines.append(']')

    def u16_arr(name, vals):
        lines.append(f'pub const {name}: [u16; {len(vals)}] = [')
        for i in range(0, len(vals), 16):
            lines.append('    ' + ', '.join(f'{x}u16' for x in vals[i:i + 16]) + ',')
        lines.append(']')

    def str_arr(name, vals):
        lines.append(f'pub const {name}: [str; {len(vals)}] = [')
        for s in vals:
            lines.append(f'    "{esc(s)}"')
        lines.append(']')

    u8_arr('COOP_P1_PART', coop_p1)
    u8_arr('COOP_P2_PART', coop_p2)
    u8_arr('HAS_COOP_LEAD', [1 if p[0] else 0 for p in present])
    u8_arr('HAS_RHYTHM', [1 if p[1] else 0 for p in present])
    u8_arr('HAS_BASS', [1 if p[2] else 0 for p in present])
    u32_arr('COOP_MAX_SCORE', coop_max)
    u16_arr('FO_MARKER_OFFSET', fo_offsets)
    u32_arr('FO_MARKER_STARTS', fo_starts)
    u8_arr('FO_MARKER_OWNER', fo_owners)
    str_arr('CHARACTERS', characters)
    str_arr('LOAD_CHARACTERS', load_characters)
    str_arr('GUITARS', guitars)
    str_arr('BASS_GUITARS', bass_guitars)
    lines.append(f'pub const FO_MARKER_COUNT_TOTAL: u64 = {len(fo_starts)}u64')
    open(os.path.join(PORT, 'src/multi_meta.blood'), 'w').write('\n'.join(lines) + '\n')
    print('wrote multi_meta.blood; fo marker segments', len(fo_starts))


if __name__ == '__main__':
    main()
