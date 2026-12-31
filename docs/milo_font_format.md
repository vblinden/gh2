# Milo PS2 font segments (`RndFont`, revision 15)

Decoding of the Font objects inside `.milo_ps2` files (standalone font
files in `expanded/ui/gen/*.milo_ps2`), enough to render the original
text: glyph atlas + per-glyph UV rect + advance + kerning + base kerning.

* Tool: `tools/milo_font.py` (uses `tools/milo_ps2_decomp.py` for the
  outer container, TOC and Tex decoding).
* Machine-readable metrics for the 23 standalone UI fonts:
  `milo_font.py --json` (an untracked local dump, not shipped).
* Engine references in `decomp/full3/decompiled.c`:
  `RndFont::Save` = `FUN_001fa690`, `RndFont::Load` = `FUN_001fa9c0`,
  glyph UVs `FUN_001f9bd0`, kern lookup `FUN_001f9e00`, string advance
  `FUN_001f9ec0`, atlas glyph builder `FUN_001f9c58`/`FUN_001fa038`,
  kern hash build `FUN_0036d978`/`FUN_001fa4b0`.
* This supersedes the partial §5 in `docs/milo_ps2_format.md`.

Statements are marked **[proven]** (binary + file evidence),
**[inferred]** (binary-supported interpretation without an editor-side
name), or **[derived]** (computed by `tools/milo_font.py` from the file
fields + atlas pixels).

## 1. Where Font segments are

Object bodies follow the root Dir TOC in order, each terminated by
`0xDEADDEAD` (`docs/milo_ps2_format.md` §3). A Font body starts with the
bytes `ad de ad de 0f 00 00 00` in the decompressed inner stream.

Standalone font files have TOC `Tex, Mat, Font, Text` and exactly five
segments (Dir, Tex rev 10, Mat rev 27, Font rev 15, Text rev 17).
Across the whole disc (`expanded/**/*.milo_ps2`) there are **38 Font
segments in 35 files** ([proven]): the 23 standalone `ui/gen` fonts
below, plus `bubble_test.font`, four Arial-state fonts
(`normal/disabled/selecting/focused.font` in
`dotdot/dotdot/system/run/ui/gen/common.milo_ps2`), `rokk.font` copies
in 7 HUD files, and `receipt.font` copies in `list_stats{,_multi}`.
Every one of the 38 parses with the layout in §2 and ends exactly at
the next `0xDEADDEAD` or EOF ([proven]). The tool accepts any file
with Font segments; the committed JSON contains only the 23 standalone
`ui/gen` fonts listed in §5.

## 2. Exact segment layout [proven]

All integers little-endian. Strings are `u32 length + bytes`, no NUL,
no padding (`FUN_002c8468` save / `FUN_002c8588` load; the
length-prefixed read helper is `FUN_002c84d0`).

| order | type | field (in-memory `this+` offset where known) |
|---|---|---|
| 1 | u32 | revision = 15 (`DAT_003dc764`) |
| 2 | 9 bytes | Object base (`FUN_002c1898`): u32 0, empty string (u32 0), u8 0 — zero in all 38 segments |
| 3 | string | **material_name**, `ObjPtr<RndMat>` at `this+0x28` (ptr at `+0x30`); saved by `FUN_003588e0` as the pointed-to object's name, e.g. `helveticablack.mat` |
| 4 | f32 | **cell_width** (`+0x1048`) |
| 5 | f32 | **cell_height** (`+0x104c`) |
| 6 | f32 | **default_text_size** (`+0x1050`) [inferred name, see §3] |
| 7 | f32 | **base_kern** (`+0x1044`) |
| 8 | string | **charset** (at `+0x1054`; raw bytes, atlas-layout order) |
| 9 | u8 | **has_kerning_table** (bool) |
| 10 | if 9: u32 count, then count × (u32 pair_word, f32 value) | kerning pairs (8 bytes each) |
| 11 | string | **fallback_name**, `ObjPtr<RndFont>` at `this+0x34` (ptr at `+0x3c`); saved by `FUN_00363ac8`, e.g. `helveticablack.font` |
| 12 | u8 | **fixed_width** (`+0x1068`, bool) |
| 13 | u8 | **flag_1074** (`+0x1074`, bool) [name uncertain, see §3] |
| 14 | u32 | **stored_tex_width** |
| 15 | u32 | **stored_tex_height** |
| 16 | f32 | **uv_scale_x** (`+0x106c`) |
| 17 | f32 | **uv_scale_y** (`+0x1070`) |
| 18 | 256 × (f32 u0, f32 v0, f32 width, f32 advance) | glyph metrics indexed by **character byte value** 0–255; unused codes are all-zero |

Segment length is therefore
`4+9 + (4+mat) + 16 + (4+charset) + 1 + (has_kern ? 4+8·kern_count : 0)
 + (4+fallback) + 2 + 8 + 8 + 4096`.
For `helveticablack`: segment offset 66633 in the inner stream, length
7983 = kern section 453 pairs × 8 bytes dominates the variance
(tapeworm/tapewormscreen segments are 28689/28701 bytes, 3050 pairs).

On load, rev ≥ 7 reads the kern table in the count+records form above
(rev 5–6 used a vector form, `FUN_0036cae8`); rev ≥ 11 reads
`fixed_width`, rev 15 (≥ 15) reads `flag_1074`, rev ≥ 13 reads the
stored tex size and rescales cell W/H by actual/stored tex size
(a no-op on disc: stored sizes always equal the file Tex size), and
rev ≥ 14 reads four glyph floats (older revisions copied advance from
width). None of the disc files use the old paths.

### 2.1 Kerning pair records

Each record is `(u32 pair_word, f32 kern)` in font units [proven].
`pair_word` low 16 bits are `(second_char << 8) | first_char`, where
the pair is (previous char, current char) — lookup is
`FUN_001f9e00(font, prev, cur)` comparing
`CONCAT11(cur, prev)` against the stored word. The high 16 bits are a
sign-extension artifact: the editor stored the pair through a C++
`short` cast to `int` (`FUN_0036d978`/`FUN_001fa4b0` read
`*(short*)pair` into an int field), so bytes 2–3 are `00 00` when the
second char < 0x80 and `ff ff` when it is ≥ 0x80. This holds for every
record in all 38 segments ([proven]; the tool warns otherwise and
still uses the low 16 bits).

At load, pairs are hashed into 32 buckets by `(c1 ^ c2) & 0x1f`
(`FUN_0036d968`, table built by `FUN_0036d978`/`FUN_001fa4b0`), each
new pair pushed at the head of its bucket chain. Duplicate pairs in a
file are therefore resolved **last occurrence wins** — and in practice
the duplicates are identical values (helveticablack 10 pairs,
helveticablackcondensed 11, clarendon 10, tapeworm{,screen} 6;
mostly a spurious duplicate `L…` row) so it does not matter.

Artifacts: seven fonts (`impactor2`, `impactor_mtv`, `postertype`,
`rokk`, `serif`, `stars`, `receipt`) have exactly one kern pair, the
dummy `('a','b') → 0.0`. `impactor` has that plus `('i','n') → +0.08`.
The four `common.milo_ps2` fonts are the only ones with
`has_kerning_table = 0`; kern for them is just `base_kern` (see §3).

### 2.2 Glyph records

`glyphs[code] = (u0, v0, width, advance)` for byte `code` 0–255,
independent of charset order (index is the byte value, `FUN_001f9bd0`).
At draw time (`FUN_001f9bd0`, used by the Text layout code):

```
uv_min = (u0, v0)
uv_max = (u0 + width * uv_scale_x, v0 + uv_scale_y)
```

so `width` is the ink/quads width in units of the cell width, the
quad height is always one full cell (`uv_scale_y`), and the baseline
is the **bottom of the cell quad**. There are no bearing, ascent,
descent or leading fields in the segment [proven]: bearings are
implicit in where ink sits inside the cell/atlas rect, and the engine
line advance is `text_size * cell_height / cell_width` (Text layout,
e.g. `FUN_001db…` line-height computation `size * (font+0x104c) /
(font+0x1048)`).

How the values were produced (`FUN_001f9c58`, editor atlas builder,
called per charset char by `FUN_001fa038`):

* proportional: `u0 = first_ink_column / canvas_w`,
  `v0 = pen_y / canvas_h`, `width = advance = ink_width_px / cell_width`;
  blank glyphs (space, missing ink) get `width = advance = 0.25`.
* fixed-width: `width = advance = 1.0` with no ink search.

Fonts with `flag_1074 = 1` instead carry editor/TTF metrics: the rect
is the glyph's layout slot (ink sits 0–2 px inside it, right edge
0–3 px short), `width != advance` for nearly every glyph (advance can
be **less** than ink width — overhanging glyphs like `A`, `W`), at
`.5`-pixel origins (`u0·W` often ends in `.5`). Fonts with
`flag_1074 = 0` carry builder metrics: ink-tight rects
(`ink_left == rect_left`, `ink_right == rect_right` for essentially
every inked glyph), `width == advance` except blank
space/tab (width 0 or 0.25, advance 0.25/0.75).
**Tab (code 9)** gets a blank glyph in builder fonts
(advance 0.75; receipt, being monospace, width = advance = 3.0 with a
rect spanning the first three atlas cells — treat tab as
advance-only whitespace, as the Label layout code does) and an
all-zero glyph in flag-1074 fonts. Every charset char has a non-zero
glyph in all 38 segments; codes outside the charset are all-zero
except tab.

### 2.3 Atlas linkage

`Font.material_name` (`X.mat`) → the Mat object of that name in the
same Dir (Mat segment rev 27 contains one length-prefixed `.tex`
string, the Tex object name) → that Tex object's embedded bitmap.
The tool resolves in that order (segment order = TOC order), falling
back to “unique embedded Tex matching the stored tex size” (used for
the HUD `rokk` copies, where the Mat walk is ambiguous among many
objects in the file). Resolution method per font is recorded in the
JSON (`atlas.resolution`).

Most atlases are pure white RGBA glyph masks (RGB = 255,255,255;
coverage in alpha, palette alpha stored 0–128 and expanded by the
engine conversion in `milo_ps2_decomp.py`). Four 8bpp atlases carry
baked grayscale/shadow art and must be composited as-is (label colour
multiplies): `helveticablackcondensed` (dark halo), `blockletters_fill`
(black outline), `cutout` (black drop shadow), `tapewormscreen`.

## 3. Header field semantics

| field | semantics | certainty |
|---|---|---|
| cell_width / cell_height (`+0x1048/+0x104c`) | Atlas cell pitch in canvas pixels. The builder steps the pen by these amounts and searches a `cell_width × cell_height` window per glyph (`FUN_001f9c58`, `FUN_001fa038`); they are also the numerators of the UV scales and of the line-height ratio. **Not** point size/ascent. | [proven] |
| default_text_size (`+0x1050`) | Values on disc are only 0, 26, 32. Label load (`FUN_001da2a0`, rev < 13) defaults the label's text-size field (`+0x150`) from `font+0x1050`, and the pre-rev-4 font loader normalized `base_kern /= +0x1050`. Interpreted as the font's default text size (whose 0 = unset; disc Text objects ≥ rev 13 store their own size). | [inferred] |
| base_kern (`+0x1044`) | Added to **every** kern pair: `kern(prev,cur) = pair_value_or_0 + base_kern` when a kern table exists, and `kern = base_kern` alone when there is no table (`FUN_001f9e00`). Skipped when either char is 0 or the font is fixed-width. Setter `FUN_001f9c50`. | [proven] |
| charset | Bytes in atlas-layout order; only used when (re)building the atlas. Font glyphs are addressed by byte value, so a renderer needs the glyph table, not the charset (except to know which codes were intended to exist). Two families on disc: builder charsets start `' ', '0', '1', …` (162-long ones end `…ÿ,0x92`; 104-long ones end at `ß`, postertype appends `,`); editor charsets start `'A', 'B', …` and end `…ÿ,°?,␣` with space last (`°` absent in helveticablackcondensed, hence 161). Uppercase-only fonts (blockletters, gunsho, rokk, …) rely on label `all_caps`. A leading `0xa0` byte triggers an editor warning/convert-to-space (`FUN_001fa038`); none of the 38 do this. | [proven] |
| fixed_width (`+0x1068`) | Monospace (“fixed width”): builder sets width = advance = 1.0, kern lookup returns 0, and layout advance is forced to 1.0 regardless of the glyph advance (`FUN_001f9c58`, `FUN_001f9e00`, `FUN_001f9ec0`, draw loop). Only `receipt` (of the 23) and `bubble_test` set it on disc. | [proven] |
| flag_1074 (`+0x1074`) | `FUN_001fa038`: if set, the editor only recomputes UV scales from the material texture; if clear, it (re)builds glyph metrics by scanning atlas ink. Correlates perfectly with the two metric styles in §2.2 (set = editor issue metrics for helveticablack/condensed, clarendon, impact, tapeworm{,screen}). No rendering effect found on PS2 for rev 15 (the loader reads file glyphs either way). Editor-side name unknown. | [inferred] |
| stored tex size + uv scales (`+0x106c/+0x1070`) | `uv_scale_x = cell_width / canvas_w`, `uv_scale_y = cell_height / canvas_h` (`FUN_001f9f60`/`FUN_001fa038`; also stored redundantly so rev ≥ 14 can skip recomputation). Canvas = stored tex size for every font **except gunsho**: scales imply a 512×512 canvas but the stored/file atlas is 256×256 (a 2×-downscaled copy; effective cell in file pixels is 36×51, and rects computed with the stored scales against the file size are correct, verified against ink in §6). | [proven] |

Derived quantities used by the tool/JSON [derived]:
`effective_cell_px = (uv_scale_x · atlas_w, uv_scale_y · atlas_h)`,
`rect_px = (u0·W, v0·H, width·uv_scale_x·W, uv_scale_y·H)` (floats;
`rect_px_rounded` in the tool's internal dicts rounds each component),
`advance_px = advance · effective_cell_w`, and `ink_bbox_px` =
`[x0, y0, x1, y1)` of alpha>0 pixels inside the rounded rect
(`null` for blank glyphs such as space).

## 4. How the engine lays out text with these metrics [proven]

For a label with text size `S` (label `+0x150`, from the Text segment —
per panel, not per font):

```
for each char c (byte):
    if c has a glyph with width > 0:
        draw quad: w = glyph.width · S,  h = S · cell_height / cell_width
                   uv = (u0, v0) .. (u0 + width·uv_scale_x, v0 + uv_scale_y)
    pen += kern(prev, c) · S          (kern includes base_kern; 0 if mono)
    pen += (fixed_width ? 1.0 : glyph.advance) · S
line advance = S · cell_height / cell_width   (before label leading)
```

(`FUN_001f9bd0` for UVs; draw/measure loops in the `FUN_001db…`
Text cluster for quad size, kern-before-advance order, and line
height.) Setting `S = effective_cell_w_px` makes one font unit equal
one native atlas pixel horizontally — the natural “native size” for
the Blood port. Missing glyphs recurse through the fallback font
pointer (`+0x3c` chain in `FUN_001f9bd0`/`FUN_001f9e00`); standalone
fonts fall back to themselves, `common.milo_ps2`'s
disabled/selecting/focused fonts fall back to `normal.font`.

## 5. Decoded values for the 23 standalone fonts

From the `milo_font.py --json` dump (also `milo_font.py` summary mode).
Segment offsets are in the decompressed inner stream of each file.

| font | cell W×H | def.text_size | base_kern | charset len | kern raw/eff | fixed | flag1074 | stored tex | atlas | seg off/len |
|---|---|---|---|---|---|---|---|---|---|---|
| `helveticablack.font` | 29×36 | 0 | 0 | 162 | 453/443 | false | true | 512×256 | 512×256 (4bpp) | 66633/7983 |
| `helveticablackcondensed.font` | 27×38 | 0 | 0 | 161 | 676/665 | false | true | 512×256 | 512×256 (8bpp) | 133174/9784 |
| `helveticathin.font` | 25×28 | 32 | 0 | 162 | 15/15 | false | false | 512×256 | 512×256 (4bpp) | 66618/4477 |
| `impactor.font` | 25×28 | 0 | 0.04 | 162 | 2/2 | false | false | 512×256 | 512×256 (4bpp) | 66588/4363 |
| `impactor2.font` | 42×28 | 0 | 0.04 | 104 | 1/1 | false | false | 512×256 | 512×256 (4bpp) | 66594/4299 |
| `impactor_mtv.font` | 42×28 | 0 | 0.04 | 104 | 1/1 | false | false | 512×256 | 512×256 (4bpp) | 66603/4305 |
| `impact.font` | 34×50 | 0 | 0 | 104 | 480/480 | false | true | 512×256 | 512×256 (4bpp) | 66579/8125 |
| `blockletters.font` | 28×42 | 0 | -0.05 | 54 | 44/44 | false | false | 512×256 | 512×256 (4bpp) | 66615/4599 |
| `blockletters_fill.font` | 28×42 | 0 | -0.1 | 104 | 43/43 | false | false | 512×256 | 512×256 (8bpp) | 133138/4651 |
| `clarendon.font` | 30×36 | 0 | 0 | 161 | 437/427 | false | true | 512×256 | 512×256 (4bpp) | 66597/7844 |
| `cutout.font` | 42×28 | 32 | -0.12 | 104 | 37/37 | false | false | 512×256 | 512×256 (8bpp) | 133069/4581 |
| `hand.font` | 25×28 | 32 | 0 | 131 | 2/2 | false | false | 512×256 | 512×256 (4bpp) | 66564/4324 |
| `oldenglish.font` | 25×28 | 32 | 0 | 162 | 10/10 | false | false | 512×256 | 512×256 (4bpp) | 66600/4431 |
| `postertype.font` | 14×21 | 26 | 0.1 | 104 | 1/1 | false | false | 256×128 | 256×128 (4bpp) | 17448/4301 |
| `rokk.font` | 28×51 | 26 | 0 | 45 | 1/1 | false | false | 256×256 | 256×256 (4bpp) | 33806/4230 |
| `serif.font` | 25×28 | 32 | 0 | 131 | 1/1 | false | false | 512×256 | 512×256 (4bpp) | 66570/4318 |
| `stars.font` | 32×32 | 32 | 0 | 2 | 1/1 | false | false | 64×32 | 64×32 (4bpp) | 2058/4189 |
| `tapeworm.font` | 39×54 | 0 | 0 | 104 | 3050/3044 | false | true | 512×256 | 512×256 (4bpp) | 66591/28689 |
| `tapewormscreen.font` | 36×50 | 0 | 0 | 104 | 3050/3044 | false | true | 512×256 | 512×256 (8bpp) | 133120/28701 |
| `dyingmarker.font` | 25×28 | 32 | 0 | 162 | 217/217 | false | false | 512×256 | 512×256 (4bpp) | 66609/6089 |
| `rockletters.font` | 32×36 | 0 | 0 | 104 | 8/8 | false | false | 512×256 | 512×256 (4bpp) | 66606/4359 |
| `receipt.font` | 28×42 | 0 | -0.15 | 104 | 1/1 | true | false | 512×256 | 512×256 (4bpp) | 66585/4295 |
| `gunsho.font` | 72×102 | 32 | 0 | 29 | 6/6 | false | false | 256×256 | 256×256 (4bpp) | 33811/4258 |

Notes: `impactor2` and `impactor_mtv` have *identical* charset,
glyph and kern data (difference is only the material); both embed
`../image/impactor2_gw.bmp`. `receipt`'s embedded bitmap source is
misspelled `../image/og/reciept_gw.bmp` on disc. `stars` has only
`*` (filled star) and `_` (outline star) — a dingbat font used for
star ratings. `gunsho` effective cell in file pixels is 36×51 (§3).

Sample glyphs (u0, v0, width, advance → rect_px, advance_px, ink):

| font/glyph | u0, v0, width, advance | rect_px [x,y,w,h] | adv_px | ink_bbox_px |
|---|---|---|---|---|
| helveticablack `A` | 0.000976562, 0.001953125, 0.793103456, 0.706896544 | [0.5, 0.5, 23, 36] | 20.5 | [1, 8, 22, 29] |
| helveticablack `W` | 0.918945312, 0.001953125, 1.0, 0.913793087 | [470.5, 0.5, 29, 36] | 26.5 | [471, 8, 498, 29] |
| helveticablack space | 0.940429688, 0.705078125, 0.103448279, 0.310344815 | [481.5, 180.5, 3, 36] | 9.0 | null (blank cell) |
| helveticablackcondensed `A` | 0.000976562, 0.001953125, 0.777777791, 0.537037015 | [0.5, 0.5, 21, 38] | 14.5 | [1, 8, 20, 31] |
| impactor `A` | 0.544921875, 0, 0.64, 0.64 | [279, 0, 16, 28] | 16.0 | [279, 5, 295, 24] |
| impactor space / tab | 0,0,0.25,0.25 / 0,0,0.75,0.75 | [0,0,6.25,28] / [0,0,18.75,28] | 6.25 / 18.75 | null |
| blockletters `A` | 0.611328125, 0, 0.678571403, 0.678571403 | [313, 0, 19, 42] | 19.0 | [313, 9, 332, 34] |
| receipt `A` (mono) | 0.6015625, 0, 1.0, 1.0 | [308, 0, 28, 42] | 28.0 | [312, 7, 332, 35] |
| gunsho `A` | 0.1640625, 0, 0.694444418, 0.694444418 | [42, 0, 25, 51] | 25.0 | [42, 10, 67, 48] |

Kern examples: helveticablack `AT`/`AV`/`AY` = −0.068965517 (=−2/29),
`AW` = −0.034482759 (=−1/29), `Av` = 0.0 (explicit zero),
`Aÿ` (second char 0xff, pair word `0xffffdd41`) = −0.068965517;
impactor `in` = +0.08 **plus** base_kern +0.04 on every pair;
blockletters `AI` = −0.04, `AL` = −0.05 (pair) − 0.05 (base);
gunsho `AY` = −0.06, `NT` = −0.08. Tapeworm kern values are pixel
multiples of 1/39 (cell width).

## 6. Validation performed

* All 38 Font segments on the disc (35 files) parse to an exact
  segment end (next `0xDEADDEAD` or EOF) with this layout; the 23
  standalone files are the ones in the `milo_font.py` metrics dump.
* Ink checks [derived]: for flag-1074=0 proportional fonts, ink
  touches both rect edges for essentially every inked glyph
  (e.g. impactor/helveticathin 160/160, blockletters 53/53,
  gunsho 28/28; ±1 px exceptions in the 8bpp
  blockletters_fill/cutout/dyingmarker from faint outline pixels).
  For flag-1074=1 fonts ink sits strictly inside the rect
  (bearings). Mono receipt: ink is centred in each full cell.
  Exactly the blank glyphs (space, tab, impactor-family 0x92) have
  no ink. No glyph rect falls outside the UV square.
* Proof renders: `tools/milo_font.py --proof-dir DIR` renders
  `GUITAR HERO II 0123456789`, `AVATAR Wavy 0123456789`,
  `The Quick Brown Fox 0123456789` (filtered to glyphs the font
  actually has) at 3× native size over a checkerboard, using the
  engine layout of §4 (advance + kern + base_kern, mono override).
  All 23 proofs were generated into a session temp directory
  (`/private/var/folders/v9/csgt7b1969qcb8s75rl0mmcm0000gn/T/opencode/fontproofs2/proof_all/`,
  not committed) and inspected:
  helveticablack (bold sans, tight `AV`), impactor (tall condensed),
  helveticablackcondensed (narrow + baked halo), helveticathin (thin
  white strokes), blockletters (white outline letters),
  blockletters_fill (filled with black outline), cutout (white with
  black drop shadow, tight leading), receipt (dot-matrix monospace,
  even cells), gunsho (dripping horror capitals, no digits — charset
  has none), stars (`*` filled + `_` outline only), rokk
  (blackletter, digits `12` only), impact/tapeworm/oldenglish/
  postertype etc. all legible and matching their atlases
  glyph-for-glyph (atlases composited over checkerboard for
  comparison; the raw atlas PNGs are white-on-transparent and look
  blank on white).
* Regenerating the `milo_font.py --json` metrics dump is
  byte-deterministic. The `--blood` snippet for all 23 fonts
  typechecks with `blood check` in a scratch package.

## 7. Tool usage

```bash
# summarise Font segments in one or more files
python3 tools/milo_font.py expanded/ui/gen/helveticablack.milo_ps2

# metrics JSON for the 23 standalone fonts (untracked local dump)
python3 tools/milo_font.py --json /tmp/milo_font_metrics.json \
    expanded/ui/gen/helveticablack.milo_ps2 \
    expanded/ui/gen/helveticablackcondensed.milo_ps2 \
    expanded/ui/gen/helveticathin.milo_ps2 \
    expanded/ui/gen/impactor.milo_ps2 expanded/ui/gen/impactor2.milo_ps2 \
    expanded/ui/gen/impactor_mtv.milo_ps2 expanded/ui/gen/impact.milo_ps2 \
    expanded/ui/gen/blockletters.milo_ps2 \
    expanded/ui/gen/blockletters_fill.milo_ps2 \
    expanded/ui/gen/clarendon.milo_ps2 expanded/ui/gen/cutout.milo_ps2 \
    expanded/ui/gen/hand.milo_ps2 expanded/ui/gen/oldenglish.milo_ps2 \
    expanded/ui/gen/postertype.milo_ps2 expanded/ui/gen/rokk.milo_ps2 \
    expanded/ui/gen/serif.milo_ps2 expanded/ui/gen/stars.milo_ps2 \
    expanded/ui/gen/tapeworm.milo_ps2 \
    expanded/ui/gen/tapewormscreen.milo_ps2 \
    expanded/ui/gen/dyingmarker.milo_ps2 \
    expanded/ui/gen/rockletters.milo_ps2 expanded/ui/gen/receipt.milo_ps2 \
    expanded/ui/gen/gunsho.milo_ps2

# atlas PNGs (white-on-transparent glyph masks) + proof renders
python3 tools/milo_font.py --atlas-dir out/atlases \
    --proof-dir out/proofs expanded/ui/gen/helveticablack.milo_ps2

# optional Blood-flavoured integer tables at native size (illustrative;
# written wherever --blood points, never into port/src by this tool)
python3 tools/milo_font.py --blood out/milo_font_meta.blood \
    expanded/ui/gen/impactor.milo_ps2
```

Files without a Font segment are reported and skipped (bulk scans
over `expanded/**/*.milo_ps2` work); a file whose TOC declares a
Font but which fails to parse is an error (non-zero exit).

### JSON schema (`milo_font.py --json`)

Top level: `format`, `tool`, `schema`, `fonts[]`. Per font:
`name` (TOC Font object name), `source_file`, segment offset/length,
`material_name`, `fallback_name`, `fallback_is_self`, `cell_width`,
`cell_height`, `default_text_size`, `base_kern`, `fixed_width`,
`flag_1074`, `charset_codes` (file order), `charset` (latin1 string),
`has_kerning_table`, `kerning` (effective map — last occurrence wins —
keyed by the two latin1 characters `(prev, cur)`, values in font
units **before** `base_kern` is added), `kerning_duplicate_pairs`
(`{pair:[c1,c2], values:[…]}` for exact reconstruction of the raw
list), `stored_tex_size`, `uv_scale`, `uv_canvas_px`,
`effective_cell_px`, `line_height_ratio`, `atlas{tex_object_name,
bitmap_source, width, height, bits_per_pixel, embedded, resolution}`,
`counts`, `warnings` (e.g. the gunsho canvas note), and `glyphs`:
compact tuples `[code, u0, v0, width, advance, rect_x_px, rect_y_px,
rect_w_px, rect_h_px, ink_bbox_px]` for every code with a non-zero
glyph record (see the `schema` block inside the JSON itself).
Floats are rounded to 9 decimal places (rects to 4) — well inside
float32 precision.

## 8. Consuming this in the Blood port (later work, not this branch)

Today the port rasterizes Liberation Sans Narrow Bold at six sizes
into one alpha atlas (`tools/build_ui_assets.py: build_fonts()`,
`port/src/font_meta.blood`, blended by `port/src/draw.blood`), with no
kerning, no font choice, and codes restricted to 32–126. To use the
original fonts:

1. Extract atlas PNGs with this tool (or `milo_ps2_decomp.py`);
   they are engine-decoded RGBA (alpha already expanded from the
   stored 0–128 range). Keep RGB as-is for the 8bpp fonts.
2. From the JSON dump, per (font, Blood size) emit
   `font_meta`-style tables scaled by
   `target_px / effective_cell_px`: crop `rect_px` from the atlas,
   scale/repack into the `ui.bin` font atlas, and set
   `GX0 = ink_bbox_x − rect_x`, `GY0 = ink_bbox_y − (rect_y + rect_h)`
   (baseline at cell bottom), `GW/GH` = ink size, `GADV` =
   `advance_px` scaled — remembering `draw_text`/`text_width` must
   then also add `(kern(prev,cur) + base_kern) · cell_w` per pair
   (pair table from the JSON; mono fonts skip kern and use advance
   1.0). `ASCENT` can be the scaled cell height (baseline at the
   cell bottom, as in the engine).
3. Select font by UI role (see `docs/ui_visual_parity_plan.md`):
   splash/title impactor/blockletters, headers
   helveticablackcondensed, body helveticablack/helveticathin,
   HUD digits/rocker text rokk, stats receipt. Extend the code range
   beyond 126 for latin1 glyphs present in `glyphs`.
4. Per-label text size still comes from the panel's Text segment
   (rev 17, `FUN_001da2a0`) — that parser is separate work; the
   font's `default_text_size` is only the old-label fallback.

`--blood` output sketches step 2's table shape at native size (it
typechecks standalone, see §6); it is not wired into `port/` here.

## 9. Remaining unknowns

* Editor-side names for `+0x1050` and `+0x1074` (inferred above; no
  PS2-runtime rendering effect depends on either for rev 15).
* Mat (rev 27) internals beyond the `.tex` reference string — not
  needed for atlas resolution.
* Text/Label segment parsing (per-panel sizes/leading/all_caps) —
  the other half of exact panel text; font metrics here are complete
  without it.
* Nothing else in the Font segment is unknown: all 38 segments on
  disc consume exactly, pair-word high bytes validate, and glyph
  rects validate against atlas ink.
