#!/usr/bin/env python3
"""Decoder/extractor for Harmonix PS2 ``.milo_ps2`` files (Guitar Hero II).

Format (reverse engineered from ``decomp/full3/decompiled.c``; see
``docs/milo_ps2_loader_notes.md`` for the full evidence trail):

Outer ``BinStream`` container
    u32 magic          0xCBBeDEAF in these files (bytes af de be cb).
                       Variants in the engine: 0xCABeDEAF = uncompressed,
                       0xCCBeDEAF = gzip-wrapped chunks.
    u32 header_size    0x210 (528).  The engine reads exactly 0x210 bytes.
    u32 chunk_count
    u32 max_chunk      largest *decompressed* chunk size
    u32 chunk_sizes[]  compressed size of every chunk
    ...                padding/garbage up to header_size (ignored)
    chunks             concatenated raw-DEFLATE streams (``zlib -15``)

    There is no DTB-style encryption on ``.milo_ps2`` data.  The DTB LCG
    cipher in ``tools/dtb.py`` is a different format.

Logical stream (concatenated decompressed chunks)
    ObjectDir root:  u32 revision (24), string dir-type, string dir-name,
    u32 fieldA, u32 fieldB, u32 object_count, then ``object_count`` pairs of
    (string type, string name) -- the table of contents.  Strings are
    u32 length + bytes, no NUL terminator, no padding.

    Object bodies follow, each terminated by a 0xDEADDEAD separator word
    (written by the Dir saver after every object).  ``Tex`` objects are
    ``RndBitmap`` revision 10 records:

        u32 0xDEADDEAD, u32 revision=10,
        Object base save (u32 0, empty string, u8 bool),
        u32 width, u32 height, u32 bits_per_pixel (4, 8 or 24),
        string source filename,
        u32 field44, u32 field48 (=1), u8 has_mips/flag,
        PS bitmap header (32 bytes, see PsTex notes in the docs),
        palette (16*4 bytes for 4bpp, 256*4 for 8bpp, none for 24bpp),
        pixel indices (linear, lo-nibble first for 4bpp),
        mip levels (pixels only, no palette repeated).

    Colour conversion follows FUN_001ae508/FUN_001b0ed8 in the engine:
    with flags==3 (every embedded texture in the PS2 disc) stored palette
    bytes are [R, G, B, alpha7], alpha = stored*255>>7, and for 8bpp the
    logical palette index is permuted by swapping index blocks 8..15 and
    16..23 within every 32-entry block.  Pixel data in the file is *not*
    GS-swizzled (swizzle flag bit 2 is clear); GS swizzling happens later
    at VRAM upload and is not part of the file format.

Usage:
    milo_ps2_decomp.py FILE...                summarise + list textures
    milo_ps2_decomp.py --toc FILE...          also list the Dir contents
    milo_ps2_decomp.py --extract DIR FILE...  write PNGs into DIR
    milo_ps2_decomp.py --all-mips --extract DIR FILE...
"""
import argparse
import os
import struct
import sys
import zlib

MAGIC_UNCOMPRESSED = 0xCABEDEAF
MAGIC_RAW_DEFLATE = 0xCBBEDEAF
MAGIC_GZIP = 0xCCBEDEAF
HEADER_SIZE = 0x210
DEADDEAD = b"\xad\xde\xad\xde"


class MiloError(ValueError):
    pass


def _u32(data, off):
    return struct.unpack_from("<I", data, off)[0]


def decompress_outer(data):
    """Return (logical_stream, info_dict) for a .milo_ps2 blob."""
    if len(data) < 16:
        raise MiloError("file too short for BinStream header")
    magic, header_size, chunk_count, max_chunk = struct.unpack_from("<IIII", data, 0)
    if magic not in (MAGIC_UNCOMPRESSED, MAGIC_RAW_DEFLATE, MAGIC_GZIP):
        raise MiloError(f"bad BinStream magic 0x{magic:08x}")
    if header_size != HEADER_SIZE:
        # The engine always reads 0x210 bytes (FUN_002c99f0).
        header_size = HEADER_SIZE
    info = {
        "magic": magic,
        "header_size": header_size,
        "chunk_count": chunk_count,
        "max_decompressed_chunk": max_chunk,
        "chunk_sizes": [],
    }
    if magic == MAGIC_UNCOMPRESSED:
        info["chunk_sizes"] = [len(data) - header_size]
        return data[header_size:], info
    if 16 + 4 * chunk_count > len(data):
        raise MiloError("chunk table overruns file")
    chunk_sizes = list(struct.unpack_from("<%dI" % chunk_count, data, 16))
    info["chunk_sizes"] = chunk_sizes
    total = header_size + sum(chunk_sizes)
    if total != len(data):
        raise MiloError(
            f"chunk table mismatch: header({header_size}) + chunks({sum(chunk_sizes)})"
            f" != file size ({len(data)})"
        )
    out = bytearray()
    off = header_size
    for size in chunk_sizes:
        chunk = data[off:off + size]
        off += size
        if magic == MAGIC_RAW_DEFLATE:
            try:
                out += zlib.decompress(chunk, -15)
            except zlib.error as exc:
                raise MiloError(f"raw-deflate chunk at {off - size}: {exc}") from exc
        else:  # gzip-wrapped chunk (FUN_002ca168 skips 10 header + 8 trailer bytes)
            try:
                out += zlib.decompress(chunk, 31)
            except zlib.error as exc:
                raise MiloError(f"gzip chunk at {off - size}: {exc}") from exc
    return bytes(out), info


def _read_string(data, off):
    if off + 4 > len(data):
        raise MiloError("string length overruns stream")
    length = _u32(data, off)
    off += 4
    if off + length > len(data):
        raise MiloError("string body overruns stream")
    return data[off:off + length], off + length


def parse_root_dir(stream):
    """Parse the ObjectDir header + table of contents."""
    if len(stream) < 4:
        raise MiloError("empty logical stream")
    revision = _u32(stream, 0)
    off = 4
    dir_type, off = _read_string(stream, off)
    dir_name, off = _read_string(stream, off)
    if off + 12 > len(stream):
        raise MiloError("root header truncated")
    field_a, field_b, count = struct.unpack_from("<III", stream, off)
    off += 12
    toc = []
    for _ in range(count):
        obj_type, off = _read_string(stream, off)
        obj_name, off = _read_string(stream, off)
        toc.append((obj_type.decode("latin1"), obj_name.decode("latin1")))
    return {
        "revision": revision,
        "type": dir_type.decode("latin1"),
        "name": dir_name.decode("latin1"),
        "field_a": field_a,
        "field_b": field_b,
        "count": count,
        "toc": toc,
        "toc_end": off,
    }


def palette_index_permute(index):
    """FUN_001b0ed8 for 8bpp with flags&2 set (all PS2 disc textures)."""
    block = index & 0x18
    if block == 0x08:
        return index + 8
    if block == 0x10:
        return index - 8
    return index


def _palette_colour(entry, flags):
    """FUN_001ae508 palette branch. entry is 4 stored bytes."""
    b0, b1, b2, b3 = entry
    if flags & 2:
        alpha = (b3 * 0xFF) >> 7
    else:
        alpha = b3
    alpha = min(255, alpha)
    if flags & 1:
        return (b0, b1, b2, alpha)
    return (b2, b1, b0, alpha)


def _level_pixels(w, h, bits):
    return (w * h * bits) // 8


def scan_textures(stream):
    """Find and validate embedded RndBitmap (Tex, revision 10) records.

    Returns a list of dicts.  Reference-only records (6 exist on the disc,
    in ui/gen/multi_compete_fo.milo_ps2) have no PS header or pixels and
    are reported with ``embedded=False``.
    """
    records = []
    pos = 0
    while True:
        i = stream.find(DEADDEAD + struct.pack("<I", 10), pos)
        if i < 0:
            break
        pos = i + 1
        rec = _try_parse_texture(stream, i)
        if rec is not None:
            records.append(rec)
    return records


def _try_parse_texture(stream, i):
    # Marker(4) + revision(4) + base Object save: u32 0, empty string, u8 bool.
    if i + 33 > len(stream):
        return None
    base_u32, base_str_len = struct.unpack_from("<II", stream, i + 8)
    base_bool = stream[i + 16]
    if base_u32 != 0 or base_str_len != 0 or base_bool not in (0, 1):
        return None
    width, height, bits, name_len = struct.unpack_from("<IIII", stream, i + 17)
    if not (0 < width <= 4096 and 0 < height <= 4096):
        return None
    if bits not in (4, 8, 16, 24, 32):
        return None
    if name_len == 0 or name_len > 255 or i + 33 + name_len > len(stream):
        return None
    filename = stream[i + 33:i + 33 + name_len]
    if not all(32 <= b < 127 for b in filename):
        return None
    fend = i + 33 + name_len
    # RndBitmap trailer after the filename: u32 field44, u32 field48, u8 flag.
    if fend + 9 > len(stream):
        return None
    field44, field48 = struct.unpack_from("<II", stream, fend)
    flag = stream[fend + 8]
    if field48 != 1 or flag not in (0, 1):
        return None
    # Reference-only record: next object separator follows immediately.
    if stream[fend + 9:fend + 13] == DEADDEAD:
        return {
            "offset": i, "width": width, "height": height, "bits": bits,
            "filename": filename.decode("latin1"), "field44": field44,
            "flag": flag, "embedded": False, "mip_count": 0, "flags": None,
            "data_offset": None, "end": fend + 9,
        }
    # PS bitmap header (32 bytes): FUN_001adf78 (save) / FUN_001ade88 (load).
    if fend + 41 > len(stream):
        return None
    ps = stream[fend + 9:fend + 41]
    if ps[0] != 1 or ps[1] != bits:
        return None
    flags, = struct.unpack_from("<I", ps, 2)
    mip_count = ps[6]
    w16, h16, row_bytes = struct.unpack_from("<HHH", ps, 7)
    if (w16, h16) != (width, height):
        return None
    if row_bytes != (width * bits) // 8 and not (bits == 4 and row_bytes == ((width + 1) * bits) // 8):
        return None
    if ps[13:32] != b"\x00" * 19:
        return None
    if mip_count > 6:
        return None
    palette_count = (1 << bits) if bits < 9 and (flags & 0x38) == 0 else 0
    palette_bytes = palette_count * 4
    data_offset = fend + 41
    total_pixels = _level_pixels(width, height, bits)
    for level in range(1, mip_count + 1):
        total_pixels += _level_pixels(width >> level, height >> level, bits)
    end = data_offset + palette_bytes + total_pixels
    if end > len(stream):
        return None
    # A real record is followed by the next object's DEADDEAD separator (or EOF).
    if end != len(stream) and stream[end:end + 4] != DEADDEAD:
        return None
    return {
        "offset": i, "width": width, "height": height, "bits": bits,
        "filename": filename.decode("latin1"), "field44": field44,
        "flag": flag, "embedded": True, "mip_count": mip_count,
        "flags": flags, "data_offset": data_offset, "end": end,
        "palette_count": palette_count,
    }


def decode_texture(stream, rec, level=0):
    """Decode one mip level to (width, height, RGBA bytes)."""
    if not rec["embedded"]:
        raise MiloError("reference-only texture has no pixel data")
    bits = rec["bits"]
    flags = rec["flags"] or 0
    w = rec["width"] >> level
    h = rec["height"] >> level
    if w == 0 or h == 0:
        raise MiloError("mip level out of range")
    palette_count = rec.get("palette_count", 0)
    base = rec["data_offset"]
    palette = []
    for k in range(palette_count):
        palette.append(_palette_colour(stream[base + k * 4:base + k * 4 + 4], flags))
    pixels_at = base + palette_count * 4
    for lv in range(level):
        pixels_at += _level_pixels(rec["width"] >> lv, rec["height"] >> lv, bits)
    pix = stream[pixels_at:pixels_at + _level_pixels(w, h, bits)]
    if len(pix) < _level_pixels(w, h, bits):
        raise MiloError("pixel data truncated")
    rgba = bytearray(w * h * 4)
    if bits == 4:
        for y in range(h):
            for x in range(w):
                byte = pix[y * ((w + 1) // 2) + (x >> 1)]
                index = (byte & 0x0F) if (x & 1) == 0 else (byte >> 4)
                rgba[(y * w + x) * 4:(y * w + x) * 4 + 4] = bytes(palette[index])
    elif bits == 8:
        for n, index in enumerate(pix[:w * h]):
            stored = palette_index_permute(index) if flags & 2 else index
            rgba[n * 4:n * 4 + 4] = bytes(palette[stored])
    elif bits == 24:
        for n in range(w * h):
            b0, b1, b2 = pix[n * 3:n * 3 + 3]
            if flags & 1:
                rgba[n * 4:n * 4 + 4] = bytes((b0, b1, b2, 255))
            else:
                rgba[n * 4:n * 4 + 4] = bytes((b2, b1, b0, 255))
    elif bits == 32:
        for n in range(w * h):
            entry = pix[n * 4:n * 4 + 4]
            rgba[n * 4:n * 4 + 4] = bytes(_palette_colour(entry, flags))
    elif bits == 16:
        for n in range(w * h):
            v, = struct.unpack_from("<H", pix, n * 2)
            alpha = 255 if v & 0x8000 else 0
            if flags & 1:
                r, g, b = (v & 0x1F) << 3, (v >> 5 & 0x1F) << 3, (v >> 10 & 0x1F) << 3
            else:
                b, g, r = (v & 0x1F) << 3, (v >> 5 & 0x1F) << 3, (v >> 10 & 0x1F) << 3
            rgba[n * 4:n * 4 + 4] = bytes((r, g, b, alpha))
    else:
        raise MiloError(f"unsupported bits-per-pixel {bits}")
    return w, h, bytes(rgba)


def write_png(path, width, height, rgba):
    """Minimal RGBA PNG writer (stdlib only)."""
    def chunk(tag, payload):
        out = struct.pack(">I", len(payload)) + tag + payload
        return out + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw += rgba[y * stride:(y + 1) * stride]
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)


def _safe_stem(name):
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)


def process_file(path, args):
    data = open(path, "rb").read()
    stream, info = decompress_outer(data)
    root = parse_root_dir(stream)
    textures = scan_textures(stream)
    rel = os.path.basename(path)
    print(f"{rel}: {info['magic']:#010x} chunks={info['chunk_count']} "
          f"logical={len(stream)} dir={root['type']}({root['revision']}) "
          f"name={root['name']!r} objects={root['count']} "
          f"textures(embedded)={sum(t['embedded'] for t in textures)} "
          f"refs={sum(not t['embedded'] for t in textures)}")
    if args.toc:
        for obj_type, obj_name in root["toc"]:
            print(f"  TOC {obj_type} {obj_name}")
    for n, tex in enumerate(textures):
        mip = f" mips={tex['mip_count']}" if tex.get("mip_count") else ""
        kind = "ref " if not tex["embedded"] else "tex "
        print(f"  {kind}@{tex['offset']} {tex['width']}x{tex['height']} "
              f"{tex['bits']}bpp{mip} {tex['filename']}")
        if args.extract:
            stem = _safe_stem(os.path.splitext(rel)[0])
            base = os.path.splitext(os.path.basename(tex["filename"]))[0]
            levels = range(tex["mip_count"] + 1) if args.all_mips else (0,)
            for level in levels:
                if not tex["embedded"]:
                    continue
                w, h, rgba = decode_texture(stream, tex, level)
                suffix = f"_mip{level}" if level else ""
                out_name = f"{stem}__{n:03d}_{_safe_stem(base)}{suffix}.png"
                write_png(os.path.join(args.extract, out_name), w, h, rgba)
    return len(textures)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="+", help=".milo_ps2 file(s)")
    ap.add_argument("--extract", metavar="DIR", help="write decoded PNGs to DIR")
    ap.add_argument("--all-mips", action="store_true", help="also decode mip levels")
    ap.add_argument("--toc", action="store_true", help="list Dir table of contents")
    args = ap.parse_args(argv)
    if args.extract:
        os.makedirs(args.extract, exist_ok=True)
    status = 0
    for path in args.files:
        try:
            process_file(path, args)
        except (MiloError, OSError, struct.error) as exc:
            print(f"{path}: error: {exc}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
