# Harmonix PS2 `.milo_ps2` format (Guitar Hero II)

Reverse-engineered from the 522 disc files in `expanded/**/*.milo_ps2` and
from the GH2 PS2 binary decompilation in `decomp/full3/decompiled.c`
(loader at `FUN_002c99f0`/`FUN_002c9e40`/`FUN_002ca168`/`FUN_002ca2b8`).
Tool: `tools/milo_ps2.py`. Statements below are marked **[proven]** when
verified against all 522 files or against the binary, **[inferred]** when
they rest on the binary/code arithmetic but have no sample, and **[unknown]**
when not yet decoded.

## 1. Outer container

All integers little-endian. **[proven for all 522 files]**

| offset | type | meaning |
|---|---|---|
| 0 | u32 | magic `0xcbbedeaf` (file bytes `af de be cb`) for every GH2 file. The binary also handling `0xcabedeaf` ("CA") and `0xccbedeaf` ("CC"), see §2. |
| 4 | u32 | header size, `528` (`0x210`) in every file. The loader seeks to this offset to read the payload (`FUN_002c99f0`: read 0x210-byte header struct, then seek to `*(header+4)`). |
| 8 | u32 | chunk count `N` (1..26 in GH2 files). |
| 12 | u32 | maximum decompressed chunk size (loader allocates its double buffers at this size + 0x100). Equals `max(decompressed chunk sizes)` in all 522 files. **[proven]** It is *not* the total decompressed size for multi-chunk files. |
| 16 | u32[N] | compressed size of each chunk, in order. Sum equals `filesize - header_size` in all 522 files. **[proven]** |
| 16+4N .. 528 | bytes | padding inside the 528-byte header struct. **Ignored by the loader** (its chunk-table cursor end is `header+16+4N`, `FUN_002c9e40`), so the contents are leftover editor-process values: pointer-like u32s in the EE heap range, format-looking constants, and the literal string `%.2f\0\0\0` at offset 520 in all 522 files. Preserve verbatim when rewriting; do not interpret. **[proven unused; contents are per-save garbage]** |
| 528 | bytes | payload: the `N` chunks concatenated, no per-chunk headers. |

Total across the disc set: 522 files, 1659 chunks. **[proven]**

## 2. Chunk compression

- **CB (all GH2 files): raw DEFLATE.** The reader (`FUN_002ca168` →
  `FUN_002ca2b8`) calls zlib `inflateInit2_(strm, -15, "1.x", 72)`,
  `inflate`, `inflateEnd` — i.e. raw deflate with no zlib/gzip wrapper.
  The writer side (`FUN_002ca338`) is `deflateInit2_(-1, 8, -15, 9, 0)`
  (default level, raw). Python: `zlib.decompress(chunk, -15)`.
  Every chunk of every file inflates cleanly this way. **[proven]**
- **CA:** uncompressed/stored chunks. In `FUN_002c9d98` the CA path reads
  the chunk bytes straight into the output buffer and `FUN_002ca168`
  skips decompression. **[proven from binary; no GH2 sample]**
- **CC:** compressed, but `FUN_002ca168` inflates the slice
  `[chunk+10, chunk_len-18)` — 10 prefix bytes and 8 trailer bytes around
  a raw-deflate stream (consistent with a gzip header+trailer, but that
  identification is **[inferred]**; no CC sample exists in GH2).
  `tools/milo_ps2.py` implements CC as raw-deflate of `raw[10:-8]`, untested.

There is no encryption and no byte-swapping at this layer. Chunk
boundaries in the decompressed stream usually fall on inner-object
boundaries (the writer flushes between objects), but extraction simply
concatenates all decompressed chunks, so this does not matter.

## 3. Inner stream (after decompression)

One logical byte stream, a sequence of **object segments**. Each segment
starts with a u32 class *revision* and is terminated by the 4 bytes
`ad de ad de` (0xDEADDEAD); the stream ends exactly on a terminator.
Caveat: that byte pattern can occur inside Tex pixel data, so naive
splitting on it can create false segments (see `multi_compete_fo`
below). Tex extraction uses computed lengths, not the split. **[proven
as the normal case]**

### 3.1 Segment 0 — root Dir (revision 24) **[proven, all 522 files]**

```
u32 24
str type        (u32 length + bytes, no NUL)   e.g. "PanelDir", "RndDir"
str name                                       e.g. "loading", "button"
u32 dir_u32_a   (semantics unknown)            e.g. 8 (button), 72 (loading)
u32 dir_u32_b   (semantics unknown)            e.g. 40 (button), 478 (loading)
u32 entry_count
entry_count x (str entry_type, str entry_name)
... Dir-class data (transform etc.) to the terminator
```

Root types seen: PanelDir (129), Character (113), RndDir (78),
CharClipSet (72), ObjectDir (48), BandCharacter (38), WorldDir (24),
WorldFx (11), and a few Band* panels. This parse succeeds with printable
strings on all 522 files. Entries are references such as
`Tex 'wing.tex'`, `Mat 'wing.mat'`, `Mesh 'wing1.mesh'`,
`Group 'loading.view'`, `Cam 'x.cam'`, `TransAnim 'x.tnm'`.

### 3.2 Other segments

Only their revision word (and, for Tex, their full layout §4) is decoded.
Revision ⇒ class mapping beyond Tex/Dir is **[unknown]**; observed
correlations only: rev 17 ≈ Text objects (small, ~220 bytes, in files
whose Dir lists a Text entry), rev 15 in `helveticablack.milo_ps2` is the
Font object (§5), rev 27/28 are frequent small geometry/material-like
segments. A full inner-object parser (Mat/Mesh/Anim/Group/Cam layouts)
remains future work.

## 4. Tex segments (revision 10) and embedded Bitmaps **[proven]**

Offsets relative to segment start (`T`):

| offset | type | meaning |
|---|---|---|
| T+0 | u32 | revision = 10 |
| T+4 | u32 | 0 in all samples |
| T+8 | u32 | 0 in all samples |
| T+12 | u8 | 0 in all samples |
| T+13 | u32 | width |
| T+17 | u32 | height |
| T+21 | u32 | bits per pixel: 4, 8, or 24 (see counts below) |
| T+25 | u32 | path-name length |
| T+29 | bytes | path name, e.g. `../textures/score_4.png`, `../image/wing.png` |

Then a nested **Bitmap** header (41 bytes when a bitmap is embedded):

| offset (from name end) | type | meaning |
|---|---|---|
| +0..+2 | bytes | 0 |
| +3 | u16 | flags, values seen: `0x01c1` (most), `0x0100`, `0x01bf`, `0x01c0`. Semantics **[unknown]**; extraction does not depend on it. |
| +5..+8 | bytes | 0 |
| +9 | u8 | 1 |
| +10 | u8 | bpp (must equal T+21) |
| +11 | u8 | 3 |
| +12..+15 | u32 | 0 |
| +16 | u16 | width again |
| +18 | u16 | height again |
| +20 | u16 | row stride, `width * bpp / 8` |
| +22..+40 | bytes | 0 |

Followed by:

- **Palette** (bpp 4: 16 entries; bpp 8: 256 entries; bpp 24: none):
  each entry 4 bytes **R,G,B,A** in that order. (Order proven by the
  gem textures: `gem_red.bmp` palettes are high in byte 0, `gem_green`
  in byte 1, `gem_blue` in byte 2.)
- **Pixel data**: `width*height*bpp/8` bytes, row-major, top row first,
  **not** PS2-GS-swizzled (see visual proof below).
  - 8bpp: one palette index per pixel.
  - 4bpp: two pixels per byte, **even pixel = low nibble**, odd = high
    nibble. (Proven against high-first: correct order is ~2× smoother
    and renders clean shapes, e.g. `gem_red`, `score_1`.)
  - 24bpp: 3 bytes per pixel (only one sample in the whole disc set,
    `mop.bmp` in `track.milo_ps2`; assumed R,G,B as stored — **[unverified]**,
    both orders look plausible on that grey-blue sample).
- **Terminator** `ad de ad de` (present in all but the `*_mip` cases below).

**Alpha range:** palette alpha is stored in **0..128**, never above 128
in any of the 2580 embedded palettes (128 is the common "opaque" value;
glyph/glyph-mask palettes use 0..128 as coverage). Faithful PNGs therefore
come out at most 50% opaque. `tools/milo_ps2.py --alpha-boost` scales
alpha ×2 (capped 255) for direct viewing; the default is faithful. **[proven]**

**Reference Tex objects:** in `ui/gen/multi_compete_fo.milo_ps2` only (6
objects), the name is followed by just 10 bytes then the terminator —
no Bitmap header/pixels. These are external references; the tool lists
them as REFERENCE and extracts nothing. **[proven]**

**`_mip` textures:** 66 embedded Tex objects (mostly `world/*/og/*_geom`
and `*_lighting`) have no terminator right after the computed pixel
length; the following bytes are further pixel-like data. These names end
in `_mip.bmp`, consistent with extra mip levels appended after the top
level. The tool extracts the top level (the headered w×h) and reports
`terminator_ok=False`. **[inferred mip-chain explanation; top-level
extraction unaffected]**

**Unnamed anomaly:** `multi_compete_fo.milo_ps2` also contains rev-10
segments with empty names that do not fit the Tex layout above (their
computed pixel length overruns the segment). Not extracted; unresolved.

### Extraction results (this disc set)

- Path-named Tex objects found by the validated scan: **2586**
  (1706×8bpp, 873×4bpp, 1×24bpp embedded; 6 reference).
- Embedded with no header errors: **2580**, of which **1411 distinct**
  (name, width, height, bpp) textures — the same texture is embedded in
  many milos (e.g. the score digits appear in both `hud` and
  `score_display`).
- Visual proof of the pixel layout (linear rows, RGBA palette,
  low-nibble-first 4bpp, no swizzle): `score_4.png` renders an upright
  "4"; the Helvetica Black atlas renders upright glyphs (below);
  `wing.png`, `chalkboard.png`, `og/splash.png` (GH2 logo art),
  `2x_star.png`, `metal1_keep.bmp` (scorpion poster) all render as
  coherent images. Indexed-source dithering speckle in flat areas is
  present in the original bitmaps and is preserved faithfully.

Representative files (tool output verified):

| file | chunks | inner bytes | embedded Tex |
|---|---|---|---|
| `ui/gen/button.milo_ps2` | 1 | 1,262 | 0 (Mat/Text/TransAnim only) |
| `ui/gen/bars.milo_ps2` | 2 | 265,062 | 1 (`bars.bmp` 512×512) |
| `hud/gen/score_display.milo_ps2` | 1 | 72,289 | 12 |
| `hud/gen/hud.milo_ps2` | 4 | 556,663 | 48 |
| `ui/gen/loading.milo_ps2` | 2 | 325,030 | 4 (chalkboard, wing, …) |
| `ui/gen/helveticablack.milo_ps2` | 1 | 74,847 | 1 (512×256 glyph atlas) |
| `track/gen/track.milo_ps2` | 6 | 717,598 | 91 |

## 5. Font segment (revision 15) — fully decoded

The rev-15 segment is the `RndFont` object. Full layout (header floats,
charset, kerning pair records, fallback-font reference, fixed-width
flag, UV scales, and the 256×(u0, v0, width, advance) glyph table),
decoded field semantics, the 23 standalone UI fonts, and validation
against the engine loader (`FUN_001fa690`/`FUN_001fa9c0`) are in
`docs/milo_font_format.md`, with `tools/milo_font.py`. (The earlier partial reading — floats
29.0/36.0 at segment offsets 35/39, a 162-byte charset at offset 55 —
is consistent with that layout.)

## 6. Tool usage

Requires Python 3 + Pillow.

```bash
# list header, chunks, root Dir, segments, textures
python3 tools/milo_ps2.py expanded/ui/gen/button.milo_ps2
python3 tools/milo_ps2.py expanded/hud/gen/hud.milo_ps2

# extract embedded Tex bitmaps as PNGs (faithful alpha 0..128)
python3 tools/milo_ps2.py --extract-textures out/hud expanded/hud/gen/hud.milo_ps2

# same, with alpha scaled x2 for direct viewing
python3 tools/milo_ps2.py --alpha-boost --extract-textures out/helv \
    expanded/ui/gen/helveticablack.milo_ps2

# dump the decompressed inner stream for hex inspection
python3 tools/milo_ps2.py --dump-inner /tmp/button.inner expanded/ui/gen/button.milo_ps2

# also list printable strings in the inner stream
python3 tools/milo_ps2.py --strings expanded/ui/gen/loading.milo_ps2
```

## 7. What remains unknown

- Full layouts of non-Tex inner objects (Mat, Mesh, Text, Group, Cam,
  TransAnim, CharClipSet animation data, …): only revisions, segment
  lengths, and Dir references are listed.
- `dir_u32_a` / `dir_u32_b` in the root Dir, and the Bitmap flags u16 —
  semantics unknown (not needed for extraction).
- Font segments are decoded in `docs/milo_font_format.md` (§5).
- CC magic variant: code-derived only, possibly gzip-wrapped deflate.
- 24bpp channel order (single sample, `mop.bmp`).
- The empty-name rev-10 segments in `multi_compete_fo.milo_ps2`.
- Whether `_mip` trailing data is a standard mip chain (top level is
  extracted regardless).
- Scene-graph semantics: Dir entries tell which objects a file contains,
  but transforms/placements inside Group/Cam/Panel segments are not parsed.
