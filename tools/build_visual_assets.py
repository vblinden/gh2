#!/usr/bin/env python3
"""Build the visual-asset sections of ui.bin plus port/src/visual_meta.blood.

This is a separate entry point for the trailing visual sections (band/
character photos, fretboard surfaces, picture tiles; see the extended
layout in tools/build_ui_assets.py). It delegates to build_ui_assets.main()
so there is a single implementation of the ui.bin layout, then appends
the milo_art section (tools/build_milo_art.py: original .milo_ps2
textures) after the pictures section, then the font_art section
(tools/build_font_art.py: original RndFont glyph atlases/metrics) after
milo_art, and finally the mesh_art section (tools/build_mesh_art.py:
original .milo_ps2 mesh geometry) after font_art, so running either
script regenerates the full file (font atlas + logos + status/poster
sprites + visual sections + milo_art + font_art + mesh_art) and all
metadata files, and build_ui_assets.py keeps working standalone
exactly as before.
"""
import build_band
import build_char_art
import build_font_art
import build_mesh_art
import build_milo_art
import build_ui_assets


if __name__ == '__main__':
    build_ui_assets.main()
    build_milo_art.main()
    build_font_art.main()
    build_mesh_art.main()
    build_char_art.main()
    build_band.main()
