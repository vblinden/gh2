#!/bin/sh
# Regenerate port data/assets from the extracted PS2 disc (disc/ and expanded/).
set -eu
cd "$(dirname "$0")/.."
export TMPDIR="$PWD/tmp"
mkdir -p "$TMPDIR"
if [ ! -f disc/GEN/MAIN.HDR ]; then
  mkdir -p disc
  7z x -y -odisc "Guitar Hero II.iso" >/dev/null
fi
# Extract the complete ARK (all UI, HUD, track, character/world art plus
# songs/config data) so visual asset builders have every source available.
python3 tools/extract_ark.py disc/GEN/MAIN.HDR disc/GEN/MAIN_0.ARK expanded
clang -O3 -o tools/vgs2wav tools/vgs2wav.c -lm
python3 tools/build_data.py
# Multiplayer per-part charts (multi_charts.bin) + multi_meta.blood
# from the same song MIDIs (co-op lead/rhythm/bass + Face-Off sections).
python3 tools/build_multi_data.py
# Delegates to build_ui_assets.py: full ui.bin incl. the trailing visual
# sections (photos/surfaces/pictures) and visual_meta.blood, plus the
# trailing milo_art section (original .milo_ps2 textures) appended by
# build_milo_art.py after the pictures section, plus the trailing
# font_art section (original RndFont atlases) appended by
# build_font_art.py after milo_art, plus the trailing mesh_art section
# (original .milo_ps2 mesh geometry) appended by build_mesh_art.py
# after font_art.
python3 tools/build_visual_assets.py
python3 tools/build_art_meta.py
python3 tools/build_audio.py
# Original non-song audio: bank SynthSamples (UI/gameplay SFX), world
# crowd streams, menu metaloops, tutorial voice -> port/web/data/sfx/
# plus port/src/sfx_meta.blood + docs/sfx_audio_manifest.md. Optional:
# skip (with a warning) when no Vorbis encoder is available instead of
# failing the whole asset build; build_audio.py above already requires
# one, so this only matters for partial/manual runs.
if command -v ffmpeg >/dev/null 2>&1 || command -v oggenc >/dev/null 2>&1; then
  python3 tools/build_sfx_assets.py
else
  echo "warning: no ffmpeg/oggenc found; skipping build_sfx_assets.py (run it later to generate port/web/data/sfx/)" >&2
fi
# Tutorial mode data: appends the 9 tutorial backing charts to
# charts.bin (after the 64 regular songs), decodes their stems, and
# regenerates tutorial_meta.blood + host VO tables + the lesson map.
# Must run after build_sfx_assets.py (VO durations align with its
# sfx_meta.TUTORIAL_FILE order included in that step's meta output).
python3 tools/build_tutorial_data.py
