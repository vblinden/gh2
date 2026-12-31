#!/usr/bin/env python3
"""Build font atlas + logo atlas + extra sprite atlas (port/assets/ui.bin)
and Blood font metrics (port/src/font_meta.blood).

ui.bin layout (GHUI header is unchanged for backwards compatibility):
  header  : b'GHUI' + <IIII atlas_w, atlas_h, logo_size, logo_count
  fonts   : atlas_w * atlas_h bytes (glyph alpha)
  logos   : logo_count * logo_size * logo_size * 4 RGBA (bonus-song band logos)
  status  : STATUS_COUNT * 64 * 128 * 4 RGBA  (expanded/ui/image/status_*_keep.png,
            the transparent character renders used by the sponsorship/status
            panels in the original UI; see expanded/ui/gen/endgame.dtb
            `status_panel` and config/gen/campaign.dtb `status_awards`)
  posters : POSTER_COUNT * 64 * 64 * 4 RGBA   (shop_*_poster_keep.png store
            posters + the generic/metalocalypse band logos)
  photos  : PHOTO_COUNT * PHOTO_STRIDE   (expanded/ui/image/og/photo_*_keep.bmp,
            128x128 P-mode; see visual sections below)
  surfaces: SURFACE_COUNT * SURFACE_STRIDE
            (expanded/track/surfaces/*_keep.bmp, 128x256 P-mode fretboard
            surface textures)
  pictures: PICTURE_COUNT * PICTURE_STRIDE
            (expanded/ui/image/picture_keep.png +
            picture_venue_keep.png, 64x64 RGB converted losslessly to
            indexed P-mode)
  milo_art: appended after the pictures section by the separate
            tools/build_milo_art.py (original .milo_ps2 textures,
            1024-byte RGBA palette + 8-bit indices per unique
            texture; see port/src/milo_art_meta.blood). This script
            writes only the sections above; build_visual_assets.py
            and build_assets.sh run the milo step afterwards. All
            offsets above are unchanged by the trailing section.

Visual sections layout (all three sections share the same per-image record
shape, appended in this order after the poster section):
  Each record is PALETTE_BYTES (768 = 256 RGB entries, zero-padded beyond
  the source palette length) followed by WIDTH*HEIGHT 8-bit palette indices
  in row-major, top-to-bottom order.  The source P-mode palette is used
  verbatim for photos/surfaces; the RGB pictures have <=256 colours and the
  adaptive-palette conversion is asserted lossless.
    photos   : stride 17152 = 768 + 128*128,  count 76,  total 1303552
    surfaces : stride 33536 = 768 + 128*256,  count 20,  total  670720
    pictures : stride  4864 = 768 +  64*64,   count  2,  total   9728
  Visual total (Game.visual_art size in port/src/state.blood): 1984000.
  Within `visual_art`: photos at offset 0, surfaces at 1303552, pictures
  at 1974272.  Palettes/pixels inside a record start at offsets 0/768.
  Exact constants and sorted IDs are generated into
  port/src/visual_meta.blood; runtime sampling/blitting lives in
  port/src/visuals.blood (namespace gh.visuals).  If the counts above ever
  change, update Game.visual_art in state.blood to match VISUAL_BYTES.

Older ui.bin files without the trailing sprite sections still load: the
Blood loader copies each trailing section only when it is fully present.

The extracted disc tree (`expanded/`) is normally at the repo root, but in
a git worktree under tmp/ it lives in the main checkout instead, so it is
located by walking up from the repo root (or $GH2_EXPANDED).
"""
import glob, json, os, re, struct
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = os.path.join(ROOT, 'port')
# GH2's UI fonts are Helvetica-black/condensed (expanded/ui/gen/
# helveticablack*.milo_ps2); Liberation Sans Narrow Bold is the closest
# metric-compatible system font, with DejaVu Sans Bold as fallback.
FONT_CANDIDATES = [
    '/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf',
    '/usr/share/fonts/opentype/urw-base35/NimbusSansNarrow-Bold.otf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    os.path.expanduser('~/Library/Fonts/LiberationSansNarrow-Bold.ttf'),
    os.path.expanduser('~/Library/Fonts/NimbusSansNarrow-Bold.otf'),
    '/Library/Fonts/LiberationSansNarrow-Bold.ttf',
    '/Library/Fonts/NimbusSansNarrow-Bold.otf',
    '/System/Library/Fonts/Supplemental/Arial Narrow Bold.ttf',
]
FONT_SIZES = [14, 18, 24, 32, 44, 60]
ATLAS_W, ATLAS_H = 1024, 640
LOGO_SIZE = 112
STATUS_W, STATUS_H = 64, 128
POSTER_W = POSTER_H = 64
# Poster sprite indices (order is part of the ui.bin format; keep stable).
POSTER_NAMES = ['character', 'guitar', 'outfit', 'skin', 'song', 'video',
                'generic', 'metalocalypse']
# Visual sections appended after the poster section (see module docstring).
# Per-image record: 768-byte RGB palette (256 entries, zero-padded) followed
# by 8-bit indexed pixels. Pixel data starts at offset 768 within a record.
PALETTE_BYTES = 256 * 3
PHOTO_W = PHOTO_H = 128
PHOTO_COUNT = 76
PHOTO_STRIDE = PALETTE_BYTES + PHOTO_W * PHOTO_H
SURFACE_W, SURFACE_H = 128, 256
SURFACE_COUNT = 20
SURFACE_STRIDE = PALETTE_BYTES + SURFACE_W * SURFACE_H
PICTURE_W = PICTURE_H = 64
PICTURE_COUNT = 2
PICTURE_STRIDE = PALETTE_BYTES + PICTURE_W * PICTURE_H
# Picture ids in record order (files expanded/ui/image/<id>_keep.png).
PICTURE_NAMES = ['picture', 'picture_venue']
VISUAL_BYTES = (PHOTO_COUNT * PHOTO_STRIDE + SURFACE_COUNT * SURFACE_STRIDE
                + PICTURE_COUNT * PICTURE_STRIDE)


def find_expanded():
    env = os.environ.get('GH2_EXPANDED')
    if env and os.path.isdir(env):
        return env
    here = ROOT
    for _ in range(5):
        cand = os.path.join(here, 'expanded')
        if os.path.isdir(os.path.join(cand, 'ui', 'image')):
            return cand
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return os.path.join(ROOT, 'expanded')


EXPANDED = find_expanded()


def pick_font(size):
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    raise RuntimeError('no usable font in ' + ', '.join(FONT_CANDIDATES))


def build_fonts():
    atlas = Image.new('L', (ATLAS_W, ATLAS_H), 0)
    x = y = 0
    row_h = 0
    fonts = []
    for size in FONT_SIZES:
        font = pick_font(size)
        ascent, descent = font.getmetrics()
        glyphs = []
        for code in range(32, 127):
            ch = chr(code)
            bbox = font.getbbox(ch, anchor='ls')
            x0, y0, x1, y1 = bbox
            w = max(0, x1 - x0)
            h = max(0, y1 - y0)
            adv = int(round(font.getlength(ch)))
            if w == 0 or h == 0 or ch == ' ':
                glyphs.append((0, 0, 0, 0, 0, 0, adv))
                continue
            if x + w + 1 > atlas.width:
                x = 0; y += row_h + 1; row_h = 0
            if y + h + 1 > atlas.height:
                raise RuntimeError('font atlas full')
            mask = Image.new('L', (w, h), 0)
            ImageDraw.Draw(mask).text((-x0, -y0), ch, font=font, fill=255, anchor='ls')
            atlas.paste(mask, (x, y))
            glyphs.append((x0, y0, w, h, x, y, adv))
            x += w + 1
            if h > row_h:
                row_h = h
        fonts.append((size, ascent, descent, glyphs))
    return atlas, fonts


def song_logo_ids():
    """Logo ids in the exact order songs_meta.blood assigns indices."""
    songs_json = os.path.join(PORT, 'data/songs.json')
    if os.path.exists(songs_json):
        meta = json.load(open(songs_json))
        return sorted(set(s['logo'] for s in meta['songs'] if s['logo']))
    # Fallback (fresh worktree without generated data): parse the committed
    # LOGO_IDS table in songs_meta.blood, which build_data.py generated
    # with the same sorted order.
    src = open(os.path.join(PORT, 'src/songs_meta.blood')).read()
    m = re.search(r'LOGO_IDS[^=]*=\s*\[(.*?)\]', src, re.S)
    if not m:
        raise RuntimeError('cannot find logo ids (no port/data/songs.json)')
    return re.findall(r'"([^"]+)"', m.group(1))


def fit_cell(im, w, h):
    im = im.convert('RGBA')
    im.thumbnail((w, h), Image.LANCZOS)
    canvas = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    canvas.paste(im, ((w - im.width) // 2, (h - im.height) // 2), im)
    return canvas


def build_logos(logo_ids):
    buf = bytearray()
    for lid in logo_ids:
        p = os.path.join(EXPANDED, 'ui/image/og', 'us_logo_' + lid + '_keep.png')
        im = Image.open(p).convert('RGBA')
        im.thumbnail((LOGO_SIZE, LOGO_SIZE), Image.LANCZOS)
        canvas = Image.new('RGBA', (LOGO_SIZE, LOGO_SIZE), (0, 0, 0, 0))
        canvas.paste(im, ((LOGO_SIZE - im.width) // 2, (LOGO_SIZE - im.height) // 2), im)
        buf += canvas.tobytes()
    return bytes(buf)


def build_status_sprites():
    paths = sorted(glob.glob(os.path.join(EXPANDED, 'ui/image', 'status_*_keep.png')))
    names, buf = [], bytearray()
    for p in paths:
        name = os.path.basename(p)[len('status_'):-len('_keep.png')]
        names.append(name)
        im = Image.open(p).convert('RGBA')
        # Crop transparent padding so the character fills its cell at
        # display size instead of floating small in a 64x128 box.
        bbox = im.getchannel('A').getbbox()
        if bbox:
            x0 = max(0, bbox[0] - 4); y0 = max(0, bbox[1] - 4)
            x1 = min(im.width, bbox[2] + 4); y1 = min(im.height, bbox[3] + 4)
            im = im.crop((x0, y0, x1, y1))
        buf += fit_cell(im, STATUS_W, STATUS_H).tobytes()
    return names, bytes(buf)


def build_poster_sprites():
    buf = bytearray()
    for name in POSTER_NAMES:
        if name in ('generic', 'metalocalypse'):
            p = os.path.join(EXPANDED, 'ui/image/og', f'us_logo_{name}_keep.png')
        else:
            p = os.path.join(EXPANDED, 'ui/image', f'shop_{name}_poster_keep.png')
        buf += fit_cell(Image.open(p), POSTER_W, POSTER_H).tobytes()
    return POSTER_NAMES, bytes(buf)


def _strip_suffix(name, suffix):
    return name[:-len(suffix)] if suffix and name.endswith(suffix) else name


def padded_palette(im):
    """256-entry RGB palette (768 bytes), zero-padded past the source length."""
    pal = list(im.getpalette() or [])
    if len(pal) > PALETTE_BYTES:
        raise RuntimeError(f'palette longer than {PALETTE_BYTES} bytes')
    pal += [0] * (PALETTE_BYTES - len(pal))
    return bytes(pal)


def build_indexed_sprites(paths, ids, w, h):
    """Palette+indices records for already-indexed (P-mode) source images."""
    if len(paths) != len(ids):
        raise RuntimeError('paths/ids length mismatch')
    buf = bytearray()
    for path, sid in zip(paths, ids):
        im = Image.open(path)
        if im.mode != 'P':
            raise RuntimeError(f'{path}: expected P-mode indexed image, got {im.mode}')
        if im.size != (w, h):
            raise RuntimeError(f'{path}: expected {w}x{h}, got {im.size}')
        pixels = im.tobytes()
        if len(pixels) != w * h:
            raise RuntimeError(f'{path}: expected {w * h} pixels, got {len(pixels)}')
        buf += padded_palette(im)
        buf += pixels
    return ids, bytes(buf)


def build_photo_sprites():
    paths = sorted(glob.glob(os.path.join(EXPANDED, 'ui/image/og', 'photo_*_keep.bmp')))
    ids = [_strip_suffix(os.path.basename(p)[len('photo_'):], '_keep.bmp')
           for p in paths]
    if len(ids) != PHOTO_COUNT:
        raise RuntimeError(f'expected {PHOTO_COUNT} photos, found {len(ids)} in '
                           f'{EXPANDED}/ui/image/og/photo_*_keep.bmp')
    return build_indexed_sprites(paths, ids, PHOTO_W, PHOTO_H)


def build_surface_sprites():
    paths = sorted(glob.glob(os.path.join(EXPANDED, 'track/surfaces', '*_keep.bmp')))
    ids = [_strip_suffix(os.path.basename(p), '_keep.bmp') for p in paths]
    if len(ids) != SURFACE_COUNT:
        raise RuntimeError(f'expected {SURFACE_COUNT} surfaces, found {len(ids)} in '
                           f'{EXPANDED}/track/surfaces/*_keep.bmp')
    return build_indexed_sprites(paths, ids, SURFACE_W, SURFACE_H)


def build_picture_sprites():
    # The two 64x64 RGB picture tiles (placeholder/venue pictures in the
    # original UI). Both use <=256 colours, so an adaptive indexed palette
    # is lossless; assert the round-trip to keep that guarantee explicit.
    buf = bytearray()
    for sid in PICTURE_NAMES:
        p = os.path.join(EXPANDED, 'ui/image', sid + '_keep.png')
        im = Image.open(p).convert('RGB')
        if im.size != (PICTURE_W, PICTURE_H):
            raise RuntimeError(f'{p}: expected {PICTURE_W}x{PICTURE_H}, got {im.size}')
        indexed = im.convert('P', palette=Image.ADAPTIVE, colors=256)
        if indexed.convert('RGB').tobytes() != im.tobytes():
            raise RuntimeError(f'{p}: indexed conversion is not lossless '
                               '(more than 256 colours?)')
        pixels = indexed.tobytes()
        if len(pixels) != PICTURE_W * PICTURE_H:
            raise RuntimeError(f'{p}: expected {PICTURE_W * PICTURE_H} pixels, '
                               f'got {len(pixels)}')
        buf += padded_palette(indexed)
        buf += pixels
    if len(PICTURE_NAMES) != PICTURE_COUNT:
        raise RuntimeError(f'expected {PICTURE_COUNT} pictures, '
                           f'found {len(PICTURE_NAMES)}')
    return list(PICTURE_NAMES), bytes(buf)


def write_visual_meta(photo_ids, surface_ids, picture_ids):
    """Generate port/src/visual_meta.blood (deterministic, committed).

    Existing font_meta arrays are untouched; this file only carries the
    visual-section counts/dimensions/offsets and the sorted image IDs.
    """
    photo_bytes = len(photo_ids) * PHOTO_STRIDE
    surface_base = photo_bytes
    surface_bytes = len(surface_ids) * SURFACE_STRIDE
    picture_base = surface_base + surface_bytes
    picture_bytes = len(picture_ids) * PICTURE_STRIDE
    visual_bytes = picture_base + picture_bytes
    if visual_bytes != VISUAL_BYTES:
        raise RuntimeError(f'visual section is {visual_bytes} bytes, but '
                           f'Game.visual_art holds {VISUAL_BYTES}; update '
                           'state.blood and the constants in this file together')
    lines = ['namespace visual_meta', '']
    lines.append(f'pub const VISUAL_BYTES: u64 = {visual_bytes}u64')
    lines.append(f'pub const PALETTE_BYTES: u64 = {PALETTE_BYTES}u64')
    lines.append(f'pub const PHOTO_COUNT: u64 = {len(photo_ids)}u64')
    lines.append(f'pub const PHOTO_W: u64 = {PHOTO_W}u64')
    lines.append(f'pub const PHOTO_H: u64 = {PHOTO_H}u64')
    lines.append(f'pub const PHOTO_STRIDE: u64 = {PHOTO_STRIDE}u64')
    lines.append(f'pub const PHOTO_BYTES: u64 = {photo_bytes}u64')
    lines.append(f'pub const PHOTO_BASE: u64 = 0u64')
    lines.append(f'pub const PHOTO_PIXEL_OFFSET: u64 = {PALETTE_BYTES}u64')
    lines.append(f'pub const SURFACE_COUNT: u64 = {len(surface_ids)}u64')
    lines.append(f'pub const SURFACE_W: u64 = {SURFACE_W}u64')
    lines.append(f'pub const SURFACE_H: u64 = {SURFACE_H}u64')
    lines.append(f'pub const SURFACE_STRIDE: u64 = {SURFACE_STRIDE}u64')
    lines.append(f'pub const SURFACE_BYTES: u64 = {surface_bytes}u64')
    lines.append(f'pub const SURFACE_BASE: u64 = {surface_base}u64')
    lines.append(f'pub const SURFACE_PIXEL_OFFSET: u64 = {PALETTE_BYTES}u64')
    lines.append(f'pub const PICTURE_COUNT: u64 = {len(picture_ids)}u64')
    lines.append(f'pub const PICTURE_W: u64 = {PICTURE_W}u64')
    lines.append(f'pub const PICTURE_H: u64 = {PICTURE_H}u64')
    lines.append(f'pub const PICTURE_STRIDE: u64 = {PICTURE_STRIDE}u64')
    lines.append(f'pub const PICTURE_BYTES: u64 = {picture_bytes}u64')
    lines.append(f'pub const PICTURE_BASE: u64 = {picture_base}u64')
    lines.append(f'pub const PICTURE_PIXEL_OFFSET: u64 = {PALETTE_BYTES}u64')
    for name, ids in (('PHOTO_IDS', photo_ids), ('SURFACE_IDS', surface_ids),
                      ('PICTURE_IDS', picture_ids)):
        lines.append(f'pub const {name}: [str; {len(ids)}] = [')
        for sid in ids:
            lines.append(f'    "{sid}"')
        lines.append(']')
    open(os.path.join(PORT, 'src/visual_meta.blood'), 'w').write('\n'.join(lines) + '\n')


def main():
    atlas, fonts = build_fonts()
    logo_ids = song_logo_ids()
    logo_bytes = build_logos(logo_ids)
    status_ids, status_bytes = build_status_sprites()
    poster_ids, poster_bytes = build_poster_sprites()
    photo_ids, photo_data = build_photo_sprites()
    surface_ids, surface_data = build_surface_sprites()
    picture_ids, picture_data = build_picture_sprites()
    visual_len = len(photo_data) + len(surface_data) + len(picture_data)
    if visual_len != VISUAL_BYTES:
        raise RuntimeError(f'visual sections total {visual_len} bytes, '
                           f'expected {VISUAL_BYTES}')
    # Binary asset file consumed by the Blood runtime (raw atlas + logos
    # + trailing sprite sections; see module docstring).
    out = bytearray()
    out += b'GHUI' + struct.pack('<IIII', ATLAS_W, ATLAS_H, LOGO_SIZE, len(logo_ids))
    out += bytes(atlas.tobytes())
    out += logo_bytes
    out += status_bytes
    out += poster_bytes
    # Trailing visual sections (photos, surfaces, pictures), in that order.
    out += photo_data
    out += surface_data
    out += picture_data
    os.makedirs(os.path.join(PORT, 'assets'), exist_ok=True)
    open(os.path.join(PORT, 'assets/ui.bin'), 'wb').write(out)
    os.makedirs(os.path.join(PORT, 'web/data'), exist_ok=True)
    open(os.path.join(PORT, 'web/data/ui.bin'), 'wb').write(out)

    lines = ['namespace font_meta', '']
    lines.append(f'pub const LOGO_COUNT: u64 = {len(logo_ids)}u64')
    lines.append(f'pub const LOGO_SIZE: u64 = {LOGO_SIZE}u64')
    lines.append(f'pub const STATUS_COUNT: u64 = {len(status_ids)}u64')
    lines.append(f'pub const STATUS_W: u64 = {STATUS_W}u64')
    lines.append(f'pub const STATUS_H: u64 = {STATUS_H}u64')
    lines.append(f'pub const STATUS_BYTES: u64 = {len(status_bytes)}u64')
    lines.append(f'pub const POSTER_COUNT: u64 = {len(poster_ids)}u64')
    lines.append(f'pub const POSTER_W: u64 = {POSTER_W}u64')
    lines.append(f'pub const POSTER_H: u64 = {POSTER_H}u64')
    lines.append(f'pub const POSTER_BYTES: u64 = {len(poster_bytes)}u64')
    lines.append(f'pub const ATLAS_W: u64 = {ATLAS_W}u64')
    lines.append(f'pub const ATLAS_H: u64 = {ATLAS_H}u64')
    lines.append(f'pub const FONT_COUNT: u64 = {len(fonts)}u64')
    lines.append(f'pub const SIZES: [u32; {len(fonts)}] = [' + ', '.join(f'{f[0]}u32' for f in fonts) + ']')
    lines.append(f'pub const ASCENT: [i32; {len(fonts)}] = [' + ', '.join(f'{f[1]}' for f in fonts) + ']')
    lines.append(f'pub const DESCENT: [i32; {len(fonts)}] = [' + ', '.join(f'{f[2]}' for f in fonts) + ']')
    flat = [g for f in fonts for g in f[3]]
    def arr(name, typ, vals):
        lines.append(f'pub const {name}: [{typ}; {len(vals)}] = [')
        for i in range(0, len(vals), 16):
            lines.append('    ' + ', '.join(str(v) for v in vals[i:i+16]) + ',')
        lines.append(']')
    arr('GX0', 'i16', [g[0] for g in flat])
    arr('GY0', 'i16', [g[1] for g in flat])
    arr('GW', 'u16', [g[2] for g in flat])
    arr('GH', 'u16', [g[3] for g in flat])
    arr('GAX', 'u16', [g[4] for g in flat])
    arr('GAY', 'u16', [g[5] for g in flat])
    arr('GADV', 'u16', [g[6] for g in flat])
    lines.append(f'pub const LOGO_IDS: [str; {len(logo_ids)}] = [')
    for lid in logo_ids:
        lines.append(f'    "{lid}"')
    lines.append(']')
    lines.append(f'pub const STATUS_IDS: [str; {len(status_ids)}] = [')
    for sid in status_ids:
        lines.append(f'    "{sid}"')
    lines.append(']')
    lines.append(f'pub const POSTER_IDS: [str; {len(poster_ids)}] = [')
    for pid in poster_ids:
        lines.append(f'    "{pid}"')
    lines.append(']')
    open(os.path.join(PORT, 'src/font_meta.blood'), 'w').write('\n'.join(lines) + '\n')
    write_visual_meta(photo_ids, surface_ids, picture_ids)
    tmp_dir = os.path.join(ROOT, 'tmp')
    os.makedirs(tmp_dir, exist_ok=True)
    atlas.save(os.path.join(tmp_dir, 'font_atlas.png'))
    print('ui.bin', len(out), 'logos', len(logo_ids), 'status', len(status_ids),
          'posters', len(poster_ids), 'photos', len(photo_ids),
          'surfaces', len(surface_ids), 'pictures', len(picture_ids),
          'visual_bytes', visual_len, 'glyphs', len(flat), 'expanded', EXPANDED)


if __name__ == '__main__':
    main()
