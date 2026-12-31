#!/usr/bin/env python3
"""Decoder/parser for Harmonix PS2 DTB files used by Guitar Hero II."""
import struct

def decrypt_ps2(data):
    if data[:1] == b'\x01':
        return data
    key = struct.unpack_from('<I', data, 0)[0]
    val1 = key
    table = [0] * 0x100
    for i in range(0x100):
        val2 = (val1 * 0x41C64E6D + 0x3039) & 0xffffffff
        val1 = (val2 * 0x41C64E6D + 0x3039) & 0xffffffff
        table[i] = ((val1 & 0x7fff0000) | (val2 >> 16)) & 0xffffffff
    i1, i2 = 0, 0x67
    out = bytearray(len(data) - 4)
    for n, b in enumerate(data[4:]):
        table[i1] ^= table[i2]
        out[n] = b ^ (table[i1] & 0xff)
        i1 = 0 if i1 + 1 >= 0xF9 else i1 + 1
        i2 = 0 if i2 + 1 >= 0xF9 else i2 + 1
    return bytes(out)

def parse(data):
    data = decrypt_ps2(data)
    pos = 1
    count = struct.unpack_from('<H', data, pos)[0]; pos += 2
    _version = struct.unpack_from('<I', data, pos)[0]; pos += 4

    def read_str(p):
        n = struct.unpack_from('<I', data, p)[0]; p += 4
        return data[p:p + n].decode('latin1'), p + n

    def item(p):
        tag = struct.unpack_from('<I', data, p)[0]; p += 4
        if tag == 0:
            v = struct.unpack_from('<i', data, p)[0]; return ('int', v), p + 4
        if tag == 1:
            v = struct.unpack_from('<f', data, p)[0]; return ('float', v), p + 4
        if tag in (2, 4, 5, 6, 7, 8, 9, 0x12, 0x20, 0x21, 0x22, 0x23, 0x24):
            s, p = read_str(p); return ('str', s), p
        if tag in (0x10, 0x11, 0x13):
            n = struct.unpack_from('<H', data, p)[0]; p += 6
            ch = []
            for _ in range(n):
                x, p = item(p); ch.append(x)
            return ('parent', ch), p
        raise ValueError(f'unknown DTB tag {tag:#x} at {p - 4:#x}')

    out = []
    for _ in range(count):
        x, pos = item(pos)
        out.append(x)
    return out

def as_dict(node):
    """Turn a DTB parent field into Python dict/list/scalar."""
    if node[0] != 'parent':
        return node[1]
    ch = node[1]
    if not ch:
        return {}
    # key/value object when first child is a string key and rest are parent fields/pairs
    if ch[0][0] == 'str' and all(c[0] == 'parent' for c in ch[1:]):
        # Could be a field value list (e.g. tracks) if its children are pairs whose keys repeat?
        # Standard: first child key is field name, remainder are sub-fields; but parent pairs of len 2 are fields.
        d = {}
        for c in ch[1:]:
            if len(c[1]) >= 2 and c[1][0][0] == 'str':
                k = c[1][0][1]
                if len(c[1]) == 2:
                    d[k] = as_dict(c[1][1])
                else:
                    # a field parent with key + inline fields (like 'song')
                    d[k] = as_dict(('parent', c[1][1:]))
            else:
                return [as_dict(x) for x in ch]
        return d
    if ch[0][0] == 'str' and len(ch) == 2 and ch[1][0] != 'parent':
        return {ch[0][1]: ch[1][1]}
    if all(c[0] == 'parent' for c in ch):
        # list of pairs (e.g. tracks entries) -> dict if keys unique, else list
        vals = []
        keys = []
        for c in ch:
            cc = c[1]
            if len(cc) == 2 and cc[0][0] == 'str':
                keys.append(cc[0][1]); vals.append(as_dict(cc[1]))
            else:
                return [as_dict(x) for x in ch]
        if len(set(keys)) == len(keys):
            return dict(zip(keys, vals))
        return vals
    return [as_dict(x) for x in ch]

def load_songs(path):
    items = parse(open(path, 'rb').read())
    songs = {}
    for it in items:
        ch = it[1]
        key = ch[0][1]
        fields = {}
        for c in ch[1:]:
            cc = c[1]
            k = cc[0][1]
            if k in ('name', 'artist', 'anim_tempo'):
                fields[k] = cc[1][1]
            else:
                fields[k] = as_dict(('parent', cc[1:]))
        songs[key] = fields
    return songs
