#!/usr/bin/env python3
"""Host-mirror contract test: every gameplay/menu SFX event ID the
Blood side can queue (gh.audio_events in port/src/audio_events.blood)
must resolve to a name+gain in BOTH hosts (port/native/main.c and
port/web/main.js), including the g3-audioevents additions:

  fixed 31..34 sp_awarded1..4 @0.79, 35..38 sp_gemhit1..4,
  39 meter_slide @0.80 (pan 0, one-shots);
  dynamic crowd-win 232..239 crowd_v<N>_win @0.65;
  dynamic claps 309..356 = venue*6+variant, per-venue stems/gains
  [0.40, 0.55, 0.55, 0.60, 0.35, 0.30, 0.30, 0.30].

The gemhit family mirrors Blood's 0.25 bank gain boosted to 0.45 in
both hosts (measured: file RMS ~-21 dBFS sits ~21 dB under full
stems at 0.25). Stop IDs must map to the loop name they stop.

Static table check (no runtime needed): run after editing either
host's SFX tables. Run: python3 tools/test_sfx_mirror.py
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAIL = []


def check(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        FAIL.append(msg)


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


native = read('port', 'native', 'main.c')
web = read('port', 'web', 'main.js')
host = read('port', 'native', 'host.c')

# ---- fixed one-shots 31..39 in both hosts ----
fixed = [
    (31, 'sp_awarded1', '0.79'), (32, 'sp_awarded2', '0.79'),
    (33, 'sp_awarded3', '0.79'), (34, 'sp_awarded4', '0.79'),
    (35, 'sp_gemhit1', '0.45'), (36, 'sp_gemhit2', '0.45'),
    (37, 'sp_gemhit3', '0.45'), (38, 'sp_gemhit4', '0.45'),
    (39, 'meter_slide', '0.8'),  # 0.80
]
for sid, name, gain in fixed:
    check(re.search(r'\{%d,\s*"%s",\s*%sf' % (sid, name, re.escape(gain)), native) is not None,
          f'native fixed {sid} {name} @{gain}')
    check(re.search(r'\b%d:\s*\{\s*name:\s*\'%s\',\s*gain:\s*%s' % (sid, name, re.escape(gain)), web) is not None,
          f'web fixed {sid} {name} @{gain}')

# legacy IDs still mapped (compat; gameplay may no longer fire them)
for sid, name in [(4, 'sp_gemhit_elec1'), (13, 'flush'), (14, 'slider_crowd1')]:
    check(f'"{name}"' in native and f"'{name}'" in web, f'legacy {sid} {name} mapped both hosts')

# ---- crowd-win 232..239 ----
win_stems = ['crowd_v1_win', 'crowd_v2_win', 'crowd_s2_win', 'crowd_v3_win',
             'crowd_v4_win', 'crowd_v5_win', 'crowd_v6_win', 'crowd_v5_win']
for venue, stem in enumerate(win_stems):
    check(f'"{stem}"' in native, f'native crowd-win venue {venue} {stem}')
    check(f"'{stem}'" in web, f'web crowd-win venue {venue} {stem}')
check(re.search(r'id >= 232 && id < 240', native) is not None, 'native win range 232..239 dispatched')
check(re.search(r'id >= 232 && id < 240', web) is not None, 'web win range 232..239 dispatched')
check('0.65' in native and '0.65' in web, 'crowd-win gain 0.65 both hosts')

# ---- claps 309..356 ----
clap_prefix = ['clap_v1_', 'clap_v2_', 'clap_s2_', 'clap_v3_',
               'clap_v4_', 'clap_v5_', 'clap_v6_', 'clap_v5_']
clap_gains = ['0.40', '0.55', '0.55', '0.60', '0.35', '0.30', '0.30', '0.30']
for venue, (pre, gain) in enumerate(zip(clap_prefix, clap_gains)):
    check(pre in native, f'native clap stem venue {venue} {pre}')
    check(pre in web, f'web clap stem venue {venue} {pre}')
for src, label in ((native, 'native'), (web, 'web')):
    m = re.search(r'CLAP_GAIN[S]?(?:\[\d*\])?\s*=\s*\{([^}]*)\}|CLAP_GAINS\s*=\s*\[([^\]]*)\]', src)
    check(m is not None, f'{label} CLAP_GAIN table present')
    if m:
        body = m.group(1) or m.group(2)
        vals = [float(v.strip().rstrip('f')) for v in body.split(',') if v.strip()]
        check(vals == [float(g) for g in clap_gains],
              f'{label} clap gains {vals} == {clap_gains}')
check(re.search(r'id >= 309 && id < 357', native) is not None, 'native clap range 309..356 dispatched')
check(re.search(r'id >= 309 && id < 357', web) is not None, 'web clap range 309..356 dispatched')

# ---- start/stop pairs for the loops g3 touches (pause crowd stop
# rides the existing stop IDs; sp_deploystart loop stop must exist)
for sid, name in [(22, 'sp_deploystart'), (23, 'sp_deploystart')]:
    check(f'"{name}"' in native and f"'{name}'" in web, f'id {sid} {name} present both hosts')

# ---- native SFX cache capacity covers the full requestable set ----
m = re.search(r'#define SFX_MAX_FILES (\d+)', host)
check(m is not None and int(m.group(1)) >= 600,
      f'native SFX_MAX_FILES >= 600 (got {m.group(1) if m else None})')

if FAIL:
    print(f'test_sfx_mirror: {len(FAIL)} failures')
    sys.exit(1)
print('test_sfx_mirror: all assertions passed')
