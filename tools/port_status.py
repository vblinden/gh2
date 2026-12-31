#!/usr/bin/env python3
"""Report instruction-level port coverage by unique FUN_<addr> references in port/src/orig/*.blood."""
import re, sys, os, json
import glob
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
orig_dir = os.path.join(ROOT, 'port/src/orig')
paths = sorted(glob.glob(os.path.join(orig_dir, '*.blood'))) if os.path.isdir(orig_dir) else []
if not paths:
    paths = [os.path.join(ROOT, 'port/src/original.blood')]
orig = '\n'.join(open(p, encoding='utf-8').read() for p in paths)
func_rows = [l.rstrip('\n').split('\t') for l in open(os.path.join(ROOT, 'decomp/out3/functions.tsv'), encoding='utf-8') if l.strip()]
all_addrs = {r[0].lower() for r in func_rows[1:]}
refs = {m.lower() for m in re.findall(r'FUN_([0-9a-fA-F]{8})', orig)}
ported = sorted(refs & all_addrs)
left = sorted(all_addrs - refs)
print(json.dumps({
    'total_functions': len(all_addrs),
    'translated_referenced': len(ported),
    'remaining': len(left),
    'percent': round(100.0 * len(ported) / max(1, len(all_addrs)), 3),
}))
if '--list-left' in sys.argv:
    for a in left:
        print('FUN_' + a)
