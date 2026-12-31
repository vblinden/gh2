#!/usr/bin/env python3
"""Extract a Guitar Hero PS2 ARK (MAIN.HDR + MAIN_0.ARK) archive."""
import argparse, os, struct

def parse_hdr(hdr_path):
    hdr = open(hdr_path, 'rb').read()
    p = 0
    version, = struct.unpack_from('<I', hdr, p); p += 4
    if version not in (2, 3):
        raise ValueError(f'unsupported ARK header version {version}')
    ark_count, = struct.unpack_from('<I', hdr, p); p += 4
    size_count, = struct.unpack_from('<I', hdr, p); p += 4
    sizes = struct.unpack_from('<%dI' % size_count, hdr, p); p += 4 * size_count
    stbl_size, = struct.unpack_from('<I', hdr, p); p += 4
    stbl = hdr[p:p + stbl_size]; p += stbl_size
    idx_count, = struct.unpack_from('<I', hdr, p); p += 4
    idx = struct.unpack_from('<%di' % idx_count, hdr, p); p += 4 * idx_count
    entry_count, = struct.unpack_from('<I', hdr, p); p += 4

    def getstr(k):
        if k < 0:
            return ''
        o = idx[k]
        e = stbl.find(b'\0', o)
        return stbl[o:e].decode('latin1')

    entries = []
    for i in range(entry_count):
        off, fi, di, size, infl = struct.unpack_from('<IiiII', hdr, p + i * 20)
        entries.append((off, getstr(di), getstr(fi), size, infl))
    return entries, sizes

def safe_rel(d, f):
    parts = [x for x in (d + '/' + f).split('/') if x not in ('', '.')]
    parts = ['dotdot' if x == '..' else x for x in parts]
    # prevent escaping destination
    return os.path.join(*parts)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('hdr')
    ap.add_argument('ark')
    ap.add_argument('out')
    ap.add_argument('--only', action='append', default=[],
                    help='extract only paths beginning with prefix (repeatable)')
    ap.add_argument('--list', action='store_true')
    args = ap.parse_args()
    entries, sizes = parse_hdr(args.hdr)
    if args.list:
        for off, d, f, size, infl in entries:
            print(f'{size:10d} {d}/{f}')
        return
    with open(args.ark, 'rb') as ar:
        total = 0
        for off, d, f, size, infl in entries:
            rel = safe_rel(d, f)
            if args.only and not any((d + '/' + f).startswith(x) or rel.startswith(x) for x in args.only):
                continue
            out_path = os.path.join(args.out, rel)
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
            ar.seek(off)
            data = ar.read(size)
            if len(data) != size:
                raise IOError(f'short read for {rel}')
            open(out_path, 'wb').write(data)
            total += size
        print(f'extracted {total/1e6:.1f} MB to {args.out}')

if __name__ == '__main__':
    main()
