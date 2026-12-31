#!/usr/bin/env python3
"""List and extract assets from Harmonix PS2 ``.milo_ps2`` files.

Outer container (all 522 GH2 PS2 files, verified):
  u32 magic        0xcbbedeaf ('CB') -- 0xcabedeaf ('CA') / 0xccbedeaf ('CC')
                   are the uncompressed / alternate compressed variants in
                   the game binary but do not occur in the GH2 disc files.
  u32 header_size  528 (0x210) in every GH2 file; payload starts here.
  u32 chunk_count  N
  u32 max_chunk    largest decompressed chunk size (buffer capacity hint)
  u32 chunk_sizes[N]  compressed size of each chunk, in order
  ... padding to header_size (ignored by the loader, see format doc)
  payload: N chunks concatenated.  'CB' chunks are raw DEFLATE streams
  (zlib wbits=-15, as in FUN_002ca2b8 in the GH2 binary: inflateInit2(-15)).

The decompressed payload is one inner Milo stream: a sequence of object
segments, each starting with a u32 class revision and terminated by the
bytes ad de ad de.  Segment 0 is the root Dir (revision 24).
Tex segments (revision 10) embed a Bitmap: palette (RGBA) plus packed
pixels.  See docs/milo_ps2_format.md for the full layout and for what is
proven vs. inferred.

Usage:
  milo_ps2.py FILE...                      list header/chunks/Dir/Tex
  milo_ps2.py --extract-textures DIR FILE  write embedded Tex bitmaps as PNG
  milo_ps2.py --dump-inner OUT FILE        write decompressed inner stream
  milo_ps2.py --strings FILE               also list printable strings
"""
import argparse
import os
import re
import struct
import sys
import zlib

MAGICS = {0xCABEDEAF: "CA", 0xCBBEDEAF: "CB", 0xCCBEDEAF: "CC"}
TERMINATOR = b"\xad\xde\xad\xde"
TEX_REVISION = 10
DIR_REVISION = 24


def parse_container(data, path="<data>"):
    """Return (header dict, [decompressed chunk, ...], inner stream)."""
    if len(data) < 16:
        raise ValueError(f"{path}: too small ({len(data)} bytes)")
    magic, header_size, chunk_count, max_chunk = struct.unpack_from("<IIII", data, 0)
    if magic not in MAGICS:
        raise ValueError(f"{path}: bad magic 0x{magic:08x} (expected af de be ca/cb/cc)")
    if not (16 + 4 * chunk_count <= header_size <= len(data)):
        raise ValueError(f"{path}: implausible header_size={header_size} for {chunk_count} chunks")
    sizes = list(struct.unpack_from(f"<{chunk_count}I", data, 16)) if chunk_count else []
    if sum(sizes) != len(data) - header_size:
        raise ValueError(
            f"{path}: chunk sizes sum {sum(sizes)} != payload {len(data) - header_size}")
    chunks = []
    off = header_size
    for i, sz in enumerate(sizes):
        raw = data[off:off + sz]
        off += sz
        kind = MAGICS[magic]
        if kind == "CA":  # uncompressed in the binary (stored)
            chunks.append(raw)
        elif kind == "CB":  # raw deflate
            chunks.append(zlib.decompress(raw, -15))
        else:  # CC: binary strips 10 prefix bytes and 8 trailer bytes, then raw-inflates
            chunks.append(zlib.decompress(raw[10:len(raw) - 8], -15))
    header = {"magic": magic, "kind": MAGICS[magic], "header_size": header_size,
              "chunk_count": chunk_count, "max_chunk": max_chunk, "chunk_sizes": sizes}
    if chunks and max_chunk != max(len(c) for c in chunks):
        print(f"warning: {path}: header max_chunk {max_chunk} != "
              f"max decompressed chunk {max(len(c) for c in chunks)}", file=sys.stderr)
    return header, chunks, b"".join(chunks)


def read_str(buf, off):
    if off + 4 > len(buf):
        raise ValueError("string overruns buffer")
    (n,) = struct.unpack_from("<I", buf, off)
    return buf[off + 4:off + 4 + n], off + 4 + n


def parse_root_dir(inner):
    """Segment 0: u32 rev=24, str type, str name, u32 a, u32 b, u32 count,
    count x (str type, str name), then Dir-class data to the terminator."""
    (rev,) = struct.unpack_from("<I", inner, 0)
    if rev != DIR_REVISION:
        return None
    type_name, off = read_str(inner, 4)
    name, off = read_str(inner, off)
    a, b, count = struct.unpack_from("<III", inner, off)
    off += 12
    entries = []
    for _ in range(count):
        et, off = read_str(inner, off)
        en, off = read_str(inner, off)
        entries.append((et.decode("latin1"), en.decode("latin1")))
    return {"type": type_name.decode("latin1"), "name": name.decode("latin1"),
            "dir_u32_a": a, "dir_u32_b": b, "entries": entries, "entries_end": off}


def split_segments(inner):
    """Split on the 0xDEADDEAD terminator.  Heuristic: the byte pattern can
    in principle occur inside Tex pixel data, producing false segments.
    Tex extraction does not rely on this (it uses computed lengths)."""
    segs = []
    off = 0
    for part in inner.split(TERMINATOR):
        segs.append((off, part))
        off += len(part) + 4
    return segs


_PATH_RE = re.compile(rb"[ -~]{1,120}\.(?:bmp|png|tga|jpg|jpeg|gif)", re.I)


def find_textures(inner):
    """Find Tex objects by their path string, validate the Bitmap header,
    and compute palette/pixel locations.  Returns a list of dicts."""
    out = []
    for m in _PATH_RE.finditer(inner):
        name = m.group()
        start = m.start()
        if start < 29:
            continue
        (nl,) = struct.unpack_from("<I", inner, start - 4)
        if nl != len(name):
            continue
        seg = start - 29
        (rev,) = struct.unpack_from("<I", inner, seg)
        if rev != TEX_REVISION:
            continue
        width, height, bpp = struct.unpack_from("<III", inner, seg + 13)
        rec = {"offset": seg, "name": name.decode("latin1"), "width": width,
               "height": height, "bpp": bpp, "embedded": False}
        post_off = start + len(name)
        # Reference Tex: only 10 bytes follow the name, then the terminator.
        if inner[post_off:post_off + 10] and inner[post_off + 10:post_off + 14] == TERMINATOR:
            out.append(rec)
            continue
        # Embedded Bitmap header: 41 bytes after the name.
        post = inner[post_off:post_off + 41]
        if len(post) < 41:
            rec["error"] = "truncated bitmap header"
            out.append(rec)
            continue
        bw, bh, stride = struct.unpack_from("<HHH", post, 16)
        rec.update({"bitmap_flags_u16": struct.unpack_from("<H", post, 3)[0],
                    "bitmap_w": bw, "bitmap_h": bh, "bitmap_stride": stride})
        if post[10] != bpp or post[11] != 3 or (bw, bh) != (width % 65536, height % 65536) \
                or stride != width * bpp // 8 or bpp not in (4, 8, 24):
            rec["error"] = (f"bitmap header mismatch (post bpp={post[10]} type={post[11]} "
                            f"{bw}x{bh} stride={stride}, Tex {width}x{height} bpp={bpp})")
            out.append(rec)
            continue
        pal_n = 16 if bpp == 4 else 256 if bpp == 8 else 0
        pal_off = post_off + 41
        pix_off = pal_off + pal_n * 4
        pix_len = width * height * bpp // 8
        rec.update({"embedded": True, "palette": inner[pal_off:pix_off],
                    "pixels": inner[pix_off:pix_off + pix_len],
                    "terminator_ok": inner[pix_off + pix_len:pix_off + pix_len + 4] == TERMINATOR})
        if len(rec["pixels"]) != pix_len:
            rec["error"] = "pixel data truncated"
        out.append(rec)
    return out


def texture_image(tex, alpha_boost=False):
    """Convert an embedded Tex dict to a PIL RGBA image."""
    from PIL import Image
    w, h, bpp = tex["width"], tex["height"], tex["bpp"]
    img = Image.new("RGBA", (w, h))
    px = img.load()
    if bpp == 24:
        pix = tex["pixels"]
        for y in range(h):
            for x in range(w):
                o = (y * w + x) * 3
                px[x, y] = (pix[o], pix[o + 1], pix[o + 2], 255)
        return img
    pal_n = 16 if bpp == 4 else 256
    pal = []
    for i in range(pal_n):
        r, g, b, a = tex["palette"][i * 4:i * 4 + 4]
        if alpha_boost:
            a = min(255, a * 2)
        pal.append((r, g, b, a))
    pix = tex["pixels"]
    for y in range(h):
        for x in range(w):
            if bpp == 8:
                idx = pix[y * w + x]
            else:  # 4bpp: even pixel is the low nibble (proven vs. high-first)
                byte = pix[y * (w // 2) + x // 2]
                idx = (byte & 15) if x % 2 == 0 else (byte >> 4)
            px[x, y] = pal[idx]
    return img


def list_file(path, show_strings=False):
    data = open(path, "rb").read()
    header, chunks, inner = parse_container(data, path)
    print(f"== {path} ({len(data)} bytes)")
    print(f"   magic=0x{header['magic']:08x} ({header['kind']}) header_size={header['header_size']} "
          f"chunks={header['chunk_count']} max_chunk={header['max_chunk']}")
    for i, (sz, chunk) in enumerate(zip(header["chunk_sizes"], chunks)):
        print(f"   chunk{i}: compressed={sz} decompressed={len(chunk)}")
    try:
        root = parse_root_dir(inner)
    except Exception as e:
        root = None
        print(f"   root Dir parse failed: {e}")
    if root:
        print(f"   root Dir: type={root['type']!r} name={root['name']!r} "
              f"dir_u32_a={root['dir_u32_a']} dir_u32_b={root['dir_u32_b']} entries={len(root['entries'])}")
        for et, en in root["entries"]:
            print(f"     entry: {et} {en!r}")
    segs = split_segments(inner)
    print(f"   inner stream: {len(inner)} bytes, {len(segs) - 1} segments (0xDEADDEAD-terminated, heuristic)")
    for i, (off, seg) in enumerate(segs[:-1]):
        rev = struct.unpack_from("<I", seg, 0)[0] if len(seg) >= 4 else -1
        print(f"     seg{i}: offset={off} len={len(seg)} revision={rev}")
    texes = find_textures(inner)
    print(f"   textures: {len(texes)} path-named Tex objects")
    for t in texes:
        if not t["embedded"]:
            print(f"     tex@{t['offset']}: {t['name']!r} {t['width']}x{t['height']} bpp={t['bpp']} "
                  f"REFERENCE (no embedded bitmap){' ERROR ' + t['error'] if 'error' in t else ''}")
        else:
            pal = "4096B" if t["bpp"] == 8 else "64B" if t["bpp"] == 4 else "none"
            print(f"     tex@{t['offset']}: {t['name']!r} {t['width']}x{t['height']} bpp={t['bpp']} "
                  f"palette={pal} pixels={len(t['pixels'])} terminator_ok={t['terminator_ok']}"
                  f"{' ERROR ' + t['error'] if 'error' in t else ''}")
    if show_strings:
        print("   printable strings (>=5 chars):")
        for m in re.finditer(rb"[ -~]{5,}", inner):
            print(f"     @{m.start()}: {m.group()[:120]!r}")
    return header, chunks, inner, texes


def extract_textures(path, outdir, alpha_boost=False):
    data = open(path, "rb").read()
    _header, _chunks, inner = parse_container(data, path)
    os.makedirs(outdir, exist_ok=True)
    written = []
    used = set()
    for t in find_textures(inner):
        if not t["embedded"] or "error" in t:
            continue
        base = os.path.basename(t["name"].replace("\\", "/"))
        stem = os.path.splitext(base)[0] or "texture"
        fname = stem + ".png"
        n = 2
        while fname in used:
            fname = f"{stem}_{n}.png"
            n += 1
        used.add(fname)
        texture_image(t, alpha_boost=alpha_boost).save(os.path.join(outdir, fname))
        written.append(fname)
    print(f"{path}: wrote {len(written)} texture(s) to {outdir}")
    return written


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--extract-textures", metavar="DIR",
                    help="extract embedded Tex bitmaps as PNGs into DIR")
    ap.add_argument("--alpha-boost", action="store_true",
                    help="scale palette alpha (stored range 0-128) by 2, capped at 255")
    ap.add_argument("--dump-inner", metavar="OUT",
                    help="write the decompressed inner stream (single file only)")
    ap.add_argument("--strings", action="store_true",
                    help="list printable strings (>=5 chars) in the inner stream")
    args = ap.parse_args()

    if args.extract_textures:
        for f in args.files:
            extract_textures(f, args.extract_textures, alpha_boost=args.alpha_boost)
        return
    if args.dump_inner:
        if len(args.files) != 1:
            ap.error("--dump-inner takes a single file")
        _h, _c, inner = parse_container(open(args.files[0], "rb").read(), args.files[0])
        open(args.dump_inner, "wb").write(inner)
        return
    for f in args.files:
        list_file(f, show_strings=args.strings)


if __name__ == "__main__":
    main()
