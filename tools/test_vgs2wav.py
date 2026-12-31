#!/usr/bin/env python3
"""Synthetic-VGS test for tools/vgs2wav.c sum-peak scaling and for
build_audio.py's joint_scale/wav_sum_peak probe math.

Builds a tiny VGS with known constant channels (band DC + guitar
DC in phase), runs vgs2wav, and asserts the auto scale uses the
time-aligned band+guitar SUM peak (limit 28000, headroom for
vorbis overshoot) instead of the old max-of-stems rule, which let
the played sum reach ~1.34 FS on loud songs.

Run: python3 tools/test_vgs2wav.py  (exit 0 = pass)
"""
import ast, os, struct, subprocess, sys, tempfile, wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write_synth_vgs(path, frame_counts):
    """Channels 0,1 = band (L/R), 2 = guitar (L). Coef 0/shift 0 with
    nibbles 7 -> constant +28672 sample per channel."""
    hdr = bytearray(0x80)
    hdr[0:4] = b'VgS!'
    for i, nframes in enumerate(frame_counts):
        struct.pack_into('<I', hdr, 8 + i * 8, 44100)
        struct.pack_into('<I', hdr, 8 + i * 8 + 4, nframes)
    # channel 3..7 rate 0 (terminator entries already zero)
    body = bytearray()
    for ch, nframes in enumerate(frame_counts):
        for _ in range(nframes):
            frame = bytes([0x00, ch] + [0x77] * 14)
            body += frame
    with open(path, 'wb') as f:
        f.write(hdr + body)


def read_wav_peak_dc(path):
    with wave.open(path, 'rb') as w:
        n = w.getnframes()
        ch = w.getnchannels()
        raw = w.readframes(n)
    vals = struct.unpack(f'<{len(raw) // 2}h', raw)
    return [vals[i] for i in range(ch)], max(vals), min(vals)


def main():
    failures = []

    def check(cond, msg):
        print(('ok   ' if cond else 'FAIL ') + msg)
        if not cond:
            failures.append(msg)

    with tempfile.TemporaryDirectory() as td:
        exe = os.path.join(td, 'vgs2wav')
        r = subprocess.run(['clang', '-O2', '-o', exe,
                            os.path.join(ROOT, 'tools/vgs2wav.c'), '-lm'],
                           capture_output=True, text=True)
        check(r.returncode == 0, f'vgs2wav compiles ({r.stderr.strip()})')
        if r.returncode != 0:
            return 1
        vgs = os.path.join(td, 'synth.vgs')
        write_synth_vgs(vgs, [200, 200, 200])  # 5600 samples/channel
        bw, gw = os.path.join(td, 'b.wav'), os.path.join(td, 'g.wav')
        r = subprocess.run([exe, vgs, bw, gw, '--guitar', '2',
                            '--vols', '0,0,0', '--pans', '-1,1,-1'],
                           capture_output=True, text=True)
        check(r.returncode == 0, f'vgs2wav runs ({r.stderr.strip()})')
        first_b, _, _ = read_wav_peak_dc(bw)
        first_g, _, _ = read_wav_peak_dc(gw)
        # Sum peak pre-scale L = 28672 (band) + 28672 (guitar) = 57344.
        # scale = 28000/57344 = 0.48828 -> each stem L ~= 14000.
        check(abs(first_b[0] - 14000) <= 3,
              f'band L DC scaled by sum peak: {first_b[0]} (expect ~14000)')
        check(abs(first_g[0] - 14000) <= 3,
              f'guitar L DC scaled by sum peak: {first_g[0]} (expect ~14000)')
        check(first_b[0] + first_g[0] <= 28003,
              f'stem sum within limit: {first_b[0] + first_g[0]} <= 28000')
        check(first_g[1] == 0, f'guitar R silent (pan -1): {first_g[1]}')

        # Explicit --scale still honoured verbatim.
        bw2, gw2 = os.path.join(td, 'b2.wav'), os.path.join(td, 'g2.wav')
        r = subprocess.run([exe, vgs, bw2, gw2, '--guitar', '2',
                            '--vols', '0,0,0', '--pans', '-1,1,-1',
                            '--scale', '0.5'], capture_output=True, text=True)
        check(r.returncode == 0, 'vgs2wav --scale runs')
        fb2, _, _ = read_wav_peak_dc(bw2)
        check(abs(fb2[0] - 14336) <= 3, f'--scale 0.5 band L: {fb2[0]} (expect 14336)')

    # build_audio.py probe math (extract the pure helpers; the
    # module top-level loads songs.json and exits without assets).
    src = open(os.path.join(ROOT, 'tools/build_audio.py')).read()
    tree = ast.parse(src)
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == 'JOINT_PEAK_LIMIT'
                for t in node.targets):
            nodes.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in ('joint_scale', 'wav_sum_peak'):
            nodes.append(node)
    ns = {'wave': wave}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), 'build_audio.py', 'exec'), ns)
    check(ns['JOINT_PEAK_LIMIT'] == 28000, f"JOINT_PEAK_LIMIT={ns['JOINT_PEAK_LIMIT']}")
    check(ns['joint_scale'](20000) == 1.0, 'joint_scale below limit = 1')
    check(abs(ns['joint_scale'](56000) - 0.5) < 1e-12, 'joint_scale(56000) = 0.5')
    with tempfile.TemporaryDirectory() as td:
        def mk_wav(name, frames):
            p = os.path.join(td, name)
            with wave.open(p, 'wb') as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(44100)
                w.writeframes(b''.join(struct.pack('<hh', *f) for f in frames))
            return p
        a = mk_wav('a.wav', [(1000, -500)] * 10)
        b = mk_wav('b.wav', [(2000, 500)] * 10)
        check(ns['wav_sum_peak'](a, b) == 3000,
              f"wav_sum_peak aligned sum: {ns['wav_sum_peak'](a, b)} (expect 3000)")

    if failures:
        print(f'test_vgs2wav: {len(failures)} failures')
        return 1
    print('test_vgs2wav: all assertions passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
