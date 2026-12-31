#!/usr/bin/env python3
"""Map functions in Ghidra's decompiled.c to string literals referenced by raw address."""
import re, sys, os

def norm_addr(s):
    try:
        v = int(s, 16)
        if v >= 0x100000000:
            v &= 0xffffffff
        return v
    except Exception:
        return None

def main(dec_path, strings_path, out_path):
    strings = {}
    with open(strings_path, encoding='utf-8', errors='replace') as f:
        next(f)
        for line in f:
            parts = line.rstrip('\n').split('\t', 1)
            if len(parts) != 2: continue
            a = norm_addr(parts[0].strip())
            if a is None: continue
            strings.setdefault(a, parts[1])
    func_re = re.compile(r'^//===== (\S+) @ ([0-9a-fA-F]+) size=(\d+) =====')
    addr_re = re.compile(r'0x([0-9a-fA-F]{5,8})')
    rows = []
    cur = None
    refs = None
    def flush():
        if cur is not None and refs:
            rows.append((cur[1], cur[0], refs))
    with open(dec_path, encoding='utf-8', errors='replace') as f:
        for line in f:
            m = func_re.match(line)
            if m:
                flush()
                cur = (m.group(1), m.group(2))
                refs = []
                continue
            if cur is None or line.startswith('//'):
                continue
            for hm in addr_re.findall(line):
                v = norm_addr(hm)
                if v in strings:
                    s = strings[v].replace('\t', ' ').replace('\n', ' ')[:160]
                    if s not in refs:
                        refs.append(s)
    flush()
    with open(out_path, 'w') as o:
        o.write('entry\tname\tstrings\n')
        for entry, name, refs in rows:
            o.write(f'{entry}\t{name}\t' + ' | '.join(refs[:12]) + '\n')
    print('functions with string refs:', len(rows), 'of', 'all')

if __name__ == '__main__':
    main(*(sys.argv[1:4] if len(sys.argv) >= 4 else ('decomp/full3/decompiled.c','decomp/out3/strings.tsv','decomp/out3/function_strings.tsv')))
