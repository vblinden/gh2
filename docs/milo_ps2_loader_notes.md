# `.milo_ps2` loader notes (GH2 PS2)

Reverse-engineered from the project's own Ghidra decompilation
(`decomp/full3/decompiled.c`, `FUN_<address>` = PS2 EE address) and verified
against all 522 `.milo_ps2` files under `expanded/`.  A working decoder is in
`tools/milo_ps2_decomp.py` (stdlib only).  Companion summary:

* **Container**: 528-byte `BinStream` header + N raw-DEFLATE chunks.  No
  encryption (the DTB LCG cipher in `tools/dtb.py` is unrelated).
* **Logical stream**: an `ObjectDir` (revision 24) with a type/name table of
  contents, then per-object bodies separated by `0xDEADDEAD`.
* **Textures**: `Tex` objects are `RndBitmap` revision 10 records holding a
  PS-specific bitmap (`PsTex`): 4bpp/8bpp indexed (linear pixels, shuffled
  8bpp palette, 7-bit alpha) or one 24bpp record, plus optional mip levels.
  2,580 embedded textures decode cleanly; 6 reference-only records exist.
* **Not** GS-swizzled in the file.  Swizzling happens later at VRAM upload.

## 1. Engine entry points

| Address | Role |
|---|---|
| `FUN_002BE928` | `DirLoader` step that creates the read stream for a `.milo` file |
| `FUN_002C99F0` | `BinStream` constructor: reads the 0x210-byte header, selects mode by magic (see §2) |
| `FUN_002CA228` | initialises a fresh BinStream header template: `[0]=magic, [1]=0x210, [2..4]=0` |
| `FUN_002C9E40` | first-chunk setup / chunk-table walk (double-buffer priming) |
| `FUN_002C9D98` | reads the next *compressed* chunk into the tail of a double buffer |
| `FUN_002CA168` | dispatches to inflate (raw vs gzip-skipping), stores decompressed size back into the chunk table |
| `FUN_002CA0D8` | reads/consumes from the current decompressed chunk (save-side counterpart `FUN_002CA338`) |
| `FUN_002CA2B8` | inflate wrapper: `FUN_002E1F98(..., -15, ...)` = `inflateInit2(windowBits=-15)`, then inflate/end (`FUN_002E2240`/`FUN_002E3AA8`) |
| `FUN_002CA338` | deflate wrapper used on save: `FUN_002DDED0(..., -1, 8, -15, 9, ...)` |
| `FUN_002C9B70` | BinStream destructor/close |
| `FUN_002BD970` | `ObjectDir::Save` — writes root header, TOC, object bodies, `0xDEADDEAD` after each |
| `FUN_002BEB70` | `DirLoader` step: reads root revision, type/name, two u32s, object count |
| `FUN_002BEF18` | `DirLoader` step: reads TOC entries and creates objects |
| `FUN_002BD7E0` | probe helper: opens a stream, polls chunks, reads the root type string |
| `FUN_001D9288` | `RndBitmap::Save` (revision word = 10, from `DAT_003DC720`) |
| `FUN_001D9408` | `RndBitmap::Load` (u32 w/h/bits if rev != 1, then filename) |
| `FUN_001D9558` | `RndTex`/`Tex` load wrapper (platform dispatch to external-file or PS in-stream bitmap) |
| `FUN_001B1008` | PS bitmap save: PS header + main bitmap + each mip bitmap |
| `FUN_001B10A0` | PS bitmap load: PS header + main bitmap, then halving loop for mips |
| `FUN_001ADF78` | PS bitmap header save (writes the 32-byte header, §4) |
| `FUN_001ADE88` | PS bitmap header load |
| `FUN_001AE970` | allocates bitmap buffer = palette (`FUN_001AE3B8`) + pixels (`FUN_001AE3A8` = row_bytes × height) |
| `FUN_001AE3B8` | palette size: `4 << bits` when `bits < 9 && (flags & 0x38) == 0` (64 B @4bpp, 1024 B @8bpp, 0 @24bpp) |
| `FUN_001AE508` / `FUN_001AE660` | stored-colour ↔ RGBA conversion for palette/direct pixels (§5) |
| `FUN_001B0ED8` | 8bpp palette index permutation (§5) |
| `FUN_001AED08` / `FUN_001AEFC8` | pixel offset/index fetch: linear when `flags & 4 == 0`; nibble select = `x & 1` |
| `FUN_003506E0` | `PsTex` constructor (calls `FUN_001D0EC8`, the `Tex` ctor) |
| `FUN_0034FEA0` | `"Tex"` type registration (`0x4174F0` = `"Tex"`) |
| strings | `0x4174E0 "RndBitmap"`, `0x4174F0 "Tex"`, `0x4174F8 "PsTex"`, `0x417500 "CubeTex"`, `0x417510 "PsMat"`; `0x4242F8 "%s: more than 6 mip levels"`; `0x41B5D0 "Invalid clut storage format"` is a GS-register *validator* string, not the loader |

Callers: reading uses `FUN_002C99F0(stream, path, 0, 0x10000, 1, 1)`
(`FUN_002BE928`, `FUN_002BD7E0`); saving a Dir uses
`FUN_002C99F0(..., 1, 0x20000, 1, 1)` in `FUN_002BDED0`.

## 2. Outer BinStream container

All fields little-endian u32.

| Offset | Field | Value on disc |
|---|---|---|
| 0 | magic | `0xCBBEDEAF` (bytes `af de be cb`) for every PS2 file. Engine variants: `0xCABEDEAF` uncompressed, `0xCCBEDEAF` gzip chunks |
| 4 | header size | `0x210` (528) — the constructor always reads exactly 0x210 bytes |
| 8 | chunk count | 1..26 on disc |
| 12 | max decompressed chunk | largest decompressed chunk size (buffer = this + 0x100, `FUN_002C9E40`) |
| 16 | chunk sizes[] | compressed size of each chunk |
| 16+4n .. 528 | padding | uninitialised authoring-memory garbage (leaked heap pointers). Ignored by the engine and by the tool |

Invariant (verified on all 522 files): `528 + sum(chunk_sizes) == file_size`.

Chunk bodies start at offset 528.  Each is an independent **raw DEFLATE**
stream (`zlib` windowBits −15, `FUN_002CA2B8`); concatenating the inflated
chunks yields one logical `BinStream`.  Chunk boundaries are arbitrary
compression blocks and routinely fall in the middle of a texture record.

Magic variants (`FUN_002CA228`, `FUN_002C9E40`, `FUN_002CA168`):

* `0xCBBEDEAF` — raw deflate chunks (all PS2 files here).
* `0xCCBEDEAF` — gzip-wrapped chunks: inflate starts 10 bytes into the
  chunk with length −18 (10-byte gzip header + 8-byte trailer).
* `0xCABEDEAF` — uncompressed: chunk count forced to 1, size = file size
  (obtained by seeking to EOF), data read directly after the header.
  Not present on this disc; implemented in the tool but untested.

There is **no encryption** in `.milo_ps2`.  The DTB LCG stream cipher
(`tools/dtb.py`, seed in the first word) applies to `.dtb` files only —
it does not appear in any Milo loading function.

## 3. Logical stream: ObjectDir root and TOC

`FUN_002BD970` (save) / `FUN_002BEB70`+`FUN_002BEF18` (load).  Strings are
`u32 length + bytes` (no NUL, no alignment padding) throughout.

```
u32 revision            = 24 on every disc file
string dir_type         e.g. PanelDir, RndDir, Character, WorldDir, ...
string dir_name         e.g. loading, button, common, track
u32 field_a             save writes (dirfield << 1); semantics not needed
u32 field_b             save writes FUN_002D3410(dir+9) (allocation hint)
u32 object_count
<object_count> x (string type, string name)     # table of contents
<object bodies...>
```

Root types across the disc: PanelDir 129, Character 113, RndDir 78,
CharClipSet 72, ObjectDir 48, BandCharacter 38, WorldDir 24, WorldFx 11,
BandCrowdMeterDir/BandScoreDisplay/BandStarMeterDir/BandStreakDisplay 2
each, BandLeadMeter 1.  Total TOC objects: 41,542.  TOC parses cleanly on
all 522 files (`--toc` flag).

After the TOC, each object's `Save`/`Load` body is followed by a
`0xDEADDEAD` separator word plus a BinStream chunk flush (`FUN_002C9988`)
in the Dir saver — i.e. in the stream a body is
`[u32 revision][fields...]` and the *next* body is preceded by the previous
body's `0xDEADDEAD`.  Texture scanning therefore anchors on
`AD DE AD DE 0A 00 00 00`.

## 4. Tex record (`RndBitmap` revision 10 + PS bitmap)

Offsets relative to the `0xDEADDEAD` marker:

```
+0   u32 0xDEADDEAD
+4   u32 revision = 10
+8   u32 0                      (Object base save, FUN_002C1898)
+12  u32 0                      (empty string: object/class name ptr)
+16  u8  0                      (bool: optional sub-object present flag, FUN_002B1058)
+17  u32 width
+21  u32 height
+25  u32 bits_per_pixel         4, 8 (24 for exactly one record, see §6)
+29  u32 filename_length
+33  filename bytes             e.g. ../image/chalkboard.png (no NUL)
     --- RndBitmap trailer (9 bytes) ---
+0   u32 field44                mostly 0xC1000000; sometimes 0, 0xC0C00000, ...
+4   u32 field48                = 1 on every record
+8   u8  flag                   0 = no mips, 1 = mips (or reference-only, §6)
     --- PS bitmap header (32 bytes, FUN_001ADF78/FUN_001ADE88) ---
+9   u8  = 1                    ("long header" selector byte)
+10  u8  bits_per_pixel         (repeats the +25 field)
+11  u32 flags                   = 3 on every embedded record (see §5)
+15  u8  mip_count               0 normally; 1..4 for *_mip textures
+16  u16 width                   (repeats +17)
+18  u16 height                  (repeats +21)
+20  u16 row_bytes               width*bits/8 (4bpp odd widths round up)
+22  19 bytes reserved          zero on disc (a fixed template written by FUN_001ADF78)
     --- pixel buffer (FUN_001B1008) ---
     palette: 16*4 B (4bpp) or 256*4 B (8bpp); none at 24bpp
     pixels:  width*height*bits/8 bytes, linear row-major
     mip levels: pixels only (no palette), each level width/2 x height/2
```

Record size is therefore
`33 + name_len + 41 + palette_bytes + Σ level_pixels`, and the following
bytes are the next object's `0xDEADDEAD` (or EOF).  This predicts the next
record offset exactly for all 2,580 embedded textures.

`FUN_001B0ED8`/`FUN_001AE508` flag bits (flags = 3 = `0b011` everywhere):

* bit 0 (1) — R/B byte order swapped relative to GS native order:
  stored bytes are `[R, G, B, A]` in that order.
* bit 1 (2) — alpha stored shifted: writer stores `(A+1)>>1`
  (`FUN_001AE660`), reader expands `A = stored*255>>7` (`FUN_001AE508`).
  So a stored alpha byte of `0x80` means opaque, `0x00` transparent.
* bit 2 (4) — GS-swizzled pixel access (`FUN_001AED08` swizzle tables at
  `DAT_003DC548` etc.).  **Clear in every file record**: file pixels are
  linear.  (Swizzling is applied later when uploading to GS VRAM.)

## 5. Pixel / palette decoding

Implemented in `tools/milo_ps2_decomp.py:decode_texture`, following the
engine's own accessors:

* **4bpp** (`FUN_001AEFC8`): pixels packed two per byte, **low nibble =
  even x**, high nibble = odd x.  No palette permutation.
* **8bpp** palette lookup is permuted (`FUN_001B0ED8`): for logical index
  `i`, stored entry is `i+8` if `(i & 0x18) == 8`, `i-8` if
  `(i & 0x18) == 16`, else `i` (blocks 8–15 and 16–23 swapped in each
  32-entry block).  Horizontal-smoothness on `chalkboard.png` improves
  from 20.8 to 4.0 mean abs diff with the permutation, and the extracted
  image is legible when applied.
* **Palette entry** (4 stored bytes `b0 b1 b2 b3`), flags=3:
  `R=b0, G=b1, B=b2, A=min(255, b3*255>>7)`.
  General form in the tool: bit0 set → `[R,G,B]` stored order, clear →
  `[B,G,R]`; bit1 set → alpha `stored*255>>7`, clear → alpha as-is
  (`FUN_001AE508`).
* **24bpp**: direct `[R,G,B]` bytes (bit0 set), alpha 255.  One record:
  `track.milo_ps2` `../textures/mop.bmp` 64×64.
* **16/32bpp** direct paths exist in the engine (`FUN_001AE508` branches)
  and are implemented in the tool, but no disc record uses them.
* **Mips**: after the base pixels, level *k* is `(w>>k) × (h>>k)` pixels
  at the same bpp, palette not repeated.  Verified sizes, e.g.
  256×128 8bpp with 3 mips adds 8192+2048+512 = 10,752 bytes.

## 6. Census and extracted assets

Over all 522 files (371 contain texture records):

| Bits | Embedded | Reference-only |
|---|---|---|
| 4bpp | 873 | 1 |
| 8bpp | 1,706 | 5 |
| 24bpp | 1 | 0 |

66 embedded textures carry mip chains (mip_count 1:5, 2:12, 3:27, 4:22);
their source names end in `_mip.bmp/png`.  The 6 reference-only records
(only in `ui/gen/multi_compete_fo.milo_ps2`; short `image/...` paths) end
right after the 9-byte trailer — no PS header, no pixels; the engine
would load those from the named external file by path instead
(`FUN_001D9558` external branch).

Common sizes: 256×256 (572), 64×64 (435), 128×128 (305), 256×128 (276),
64×32 (160), 128×64 (136), 32×32 (131), 32×64 (119); max 512×512.

Spot-checked extractions (tool `--extract`, PNG output):

* `track/gen/track.milo_ps2` → 91 textures (`spade_orange` = orange spade
  on transparency, `mop` 24bpp pearlescent texture).
* `ui/gen/loading.milo_ps2` → `chalkboard` 512×512 (legible chalk writing,
  correct orientation), `wing` 128×64 (wing logo), `tape_sm`, `splat_gw`.
* `hud/gen/score_display.milo_ps2` → 12 textures; `score_4.png` is the
  digit “4”, etc.
* `ui/gen/helveticablack.milo_ps2` → 512×256 white-on-transparent glyph
  atlas (alpha ramp 255→0 across palette entries 0–15), glyphs correct.
* `ui/gen/button.milo_ps2` → no embedded textures (references external
  `button.mat/.txt/.tnm` only), TOC = Mat/Text/TransAnim.
* `world/arena/og/gen/arena_geom.milo_ps2` → mip chain of
  `street_props_mip` decodes level-by-level correctly.

Tool validation run: decompress + TOC-parse + texture-scan + decode every
level of every texture for all 522 files — 2,586 records (2,580 embedded +
6 references), 0 failures.

## 7. Remaining unknowns / not implemented

* **Non-texture object bodies** (Mat rev 27, Mesh, Group, TransAnim,
  ParticleSys, …) are not parsed here — except Font (rev 15), whose
  glyph metrics/kerning are decoded in `docs/milo_font_format.md`
  (`tools/milo_font.py`).  The TOC gives their
  type/name inventory; their bodies follow the same
  `[revision][fields]` + `0xDEADDEAD` pattern (e.g. Mat load
  `FUN_001CE8B8`, save `FUN_001CE158`, revision `DAT_003DC70C` = 27).
  Recovering scene graphs (meshes/materials/transforms) is the next step
  for full UI-scene parity, using the TOC order.
* **`field44`** (float-looking: 0xC1000000 = −8.0, 0x00000000, 0xC0C00000 =
  −3.0, …) and **`field48`** (=1 everywhere) in the RndBitmap trailer, and
  the two root u32s (`field_a`, `field_b`), are recorded but not decoded.
  `field44` is at `this+0x44` in `FUN_001D9288`; it does not affect pixels.
* **Cabe/ccbe containers** are implemented from the decompiled branches
  but have no disc samples to validate against.
* **GS VRAM upload swizzling** (`PsTex` VRAM allocator around
  `FUN_0034Fxxx`–`FUN_0035xxxx`, TEX0/TEXCLUT programming) is irrelevant to
  file extraction (file pixels are linear) and was not ported.
* **CubeTex** (`0x417500`, “Bitmap is not square” string at `0x426EB8`):
  no cube-texture records were found among the rev-10 scan; any cube faces
  on disc appear as ordinary square Tex records.
* The 19 reserved PS-header bytes are zero on disc; the tool requires
  zero for record validation (matches every embedded record).
