#!/usr/bin/env python3
"""Structural tests for tools/build_multi_data.py output.

Reads the generated port/assets/multi_charts.bin + port/src/multi_meta.blood
(run tools/build_multi_data.py first) and asserts the multiplayer chart
rules: co-op part assignment counts, Face-Off marker slots covering the
lead chart per difficulty (player-slot pitch base+9/base+10 markers;
unison notes appear in both slots), marker-segment metadata sanity, and
coop_max_scores.dtb values.
"""
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, 'port/assets/multi_charts.bin')
META = os.path.join(ROOT, 'port/src/multi_meta.blood')


def blood_array(text, name, cast):
    m = re.search(rf'pub const {name}: \[[^]]+\] = \[(.*?)\n\]', text, re.S)
    assert m, name
    return [cast(x) for x in re.findall(r'(\d+)u(?:8|16|32)', m.group(1))]


def main():
    assert os.path.exists(BIN), 'run tools/build_multi_data.py first'
    data = open(BIN, 'rb').read()
    assert data[:4] == b'GHMU'
    ver, songs, slots = struct.unpack_from('<III', data, 4)
    assert (ver, songs, slots) == (1, 64, 6), (ver, songs, slots)
    n_idx = songs * slots * 4
    index = [struct.unpack_from('<IIII', data, 16 + i * 16) for i in range(n_idx)]
    blob_base = 16 + n_idx * 16

    def notes_of(song, slot, diff):
        off, nn, ns, flag = index[((song * slots) + slot) * 4 + diff]
        base = blob_base + off
        recs = [struct.unpack_from('<IIBBHHH', data, base + i * 16) for i in range(nn)]
        sp_n = struct.unpack_from('<I', data, base + nn * 16)[0]
        assert sp_n == ns, (song, slot, diff, sp_n, ns)
        return recs, flag

    text = open(META).read()
    p1 = blood_array(text, 'COOP_P1_PART', int)
    p2 = blood_array(text, 'COOP_P2_PART', int)
    assert len(p1) == len(p2) == 64
    assert sum(1 for x in p1 if x == 1) == 15, p1
    assert sum(1 for x in p2 if x == 2) == 17, p2
    assert sum(1 for x in p2 if x == 3) == 47, p2

    for song in range(64):
        # Co-op slots are playable (non-empty at every difficulty).
        for slot in (p1[song], p2[song]):
            for diff in range(4):
                recs, _ = notes_of(song, slot, diff)
                assert len(recs) > 0, (song, slot, diff)
        # Face-Off marker slots cover the lead chart: every lead note
        # record appears in at least one slot; unison notes (both
        # player markers active) appear in both, so the summed count
        # exceeds the lead count by exactly the unison overlap.
        for diff in range(4):
            lead, _ = notes_of(song, 0, diff)
            f1, _ = notes_of(song, 4, diff)
            f2, _ = notes_of(song, 5, diff)
            assert len(f1) >= 1 and len(f2) >= 1, (song, diff)
            assert len(f1) + len(f2) >= len(lead), (song, diff, len(f1), len(f2), len(lead))
            assert set(f1) | set(f2) == set(lead), (song, diff)

    owners = blood_array(text, 'FO_MARKER_OWNER', int)
    starts = blood_array(text, 'FO_MARKER_STARTS', int)
    offsets = blood_array(text, 'FO_MARKER_OFFSET', int)
    assert len(owners) == len(starts) == offsets[-1] > 958, (len(owners), len(starts), offsets[-1])
    assert set(owners) <= {0, 1, 2}, set(owners)
    for song in range(64):
        seg = starts[offsets[song]:offsets[song + 1]]
        assert seg == sorted(seg) and len(seg) >= 1, song
        seg_owners = owners[offsets[song]:offsets[song + 1]]
        assert all(a != b for a, b in zip(seg_owners, seg_owners[1:])), song

    # coop_max_scores.dtb snapshot values (song order = songs_meta IDS).
    meta_text = open(os.path.join(ROOT, 'port/src/songs_meta.blood')).read()
    ids = re.findall(r'"([^"]+)"', re.search(r'pub const IDS: \[str; \d+\] = \[(.*?)\]', meta_text, re.S).group(1))
    coop_max = blood_array(text, 'COOP_MAX_SCORE', int)
    assert len(ids) == 64 and len(coop_max) == 256
    beast = ids.index('beastandtheharlot')
    assert coop_max[beast * 4:beast * 4 + 4] == [76573, 93765, 139324, 176400]
    shout = ids.index('shoutatthedevil')
    assert coop_max[shout * 4:shout * 4 + 4] == [33209, 46347, 71549, 74085]
    trogdor = ids.index('trogdor')
    assert coop_max[trogdor * 4:trogdor * 4 + 4] == [23160, 34310, 51594, 74904]

    print('test_multi_data: OK (64 songs, 15 coop-lead / 17 rhythm / 47 bass,',
          'face-off marker slots cover lead,', len(owners), 'marker segments)')


if __name__ == '__main__':
    main()
