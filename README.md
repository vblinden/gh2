# 🎸 Guitar Hero II, rebuilt in Blood

A fan port of **Guitar Hero II** (PS2, PAL, `SLES_544.42`) that runs in your browser and as a native app. It is
not an emulator: the game is rewritten in [Blood](https://blood-lang.org/), with its own software 3D renderer,
and it plays from data you extract from your own disc.

> **Bring your own disc.** This repository holds no game files: no songs, art, models, scripts or raw extracted
> data. This is an unofficial project, not affiliated with or endorsed by the game's publisher or developers.

## What works

- Every one of the 64 songs (40 career, 24 bonus) on all four difficulties, with hammer-ons, pull-offs, sustains,
  star power, whammy and the rock meter
- Career across the 8 venues, with the store, characters, outfits, guitars, profiles and saves
- Practice, all 14 training lessons, options and calibration
- Local 2-player Co-op, Face-Off and Pro Face-Off with per-player charts and HUD
- Eight 3D venues with an animated band and crowd, camera cuts, lighting, particles and highway effects
- The original menus, HUD, fonts and word art, decoded from the disc data

It is still a work in progress. Some animation, effects and menu details differ from PS2 footage, and the
remaining gaps are listed honestly in [HANDOVER.md](HANDOVER.md).

## How it's written

About 47,000 lines of Blood (not counting generated tables), plus 379,000 lines of translated PS2 functions in
`port/src/orig/` and thin C and JavaScript hosts.

- **Read, don't guess.** Rules, timings, layouts and visuals come from the disc's data and scripts, or from
  reading the PS2 executable. Where something is a guess, the docs say so.
- **Instruction-level translation.** The game's 11,489 PS2 functions live in `port/src/orig/`, one Blood function
  per address, with tests. The translation coverage numbers are a static audit, not a proof of equivalence.
- **No GPU API for 3D.** Venues and characters are drawn by a software rasterizer on worker threads.
- **One core, two hosts.** SDL2 on macOS and Linux; WebAssembly, Web Workers and an audio worklet in the browser.
- **Built with an AI.** [HANDOVER.md](HANDOVER.md) is the guide it follows.

```
your ISO ──> tools/*.py ──> port/assets + port/web/data ──> Blood game ──┬─> native app (SDL2)
                                                                        └─> browser (WASM)
```

## Play it yourself

### 1. What you need

- Your own ISO of the PAL PS2 release (`SLES_544.42`), placed or symlinked as `Guitar Hero II.iso` in the
  repository root
- Several GB of free disk space
- [Blood](https://blood-lang.org/), installed in `~/.blood/bin`
- Python 3 with Pillow, `7z`, ffmpeg, `oggenc` (vorbis-tools), SDL2 and pkg-config, plus a C compiler (clang)

On macOS, with Xcode command line tools installed:

```sh
brew install p7zip ffmpeg vorbis-tools sdl2 pkg-config
python3 -m pip install Pillow
```

### 2. Unpack your disc and build the game data

```sh
ln -s "/path/to/your.iso" "Guitar Hero II.iso"
./tools/build_assets.sh
```

This extracts the disc, converts the charts, decodes the audio stems and packs the art. It takes a while.

### 3. Build and run

Native (macOS; on Linux use `port/build-native-linux.sh`):

```sh
cd port
./build-native-macos.sh
./gh2-native
```

Run the native app from `port/` so it finds `assets/` and `web/data/`.

Browser:

```sh
port/build-web.sh
python3 -m http.server 8090 --directory port/web
```

Then open <http://127.0.0.1:8090/>.

These steps have not been tried from a clean checkout on a second machine. If one fails, please open an issue.

## Controls

| Action | Player 1 | Player 2 |
|---|---|---|
| Frets (green to orange) | `A` `S` `D` `F` `G` | `U` `I` `O` `J` `K` |
| Strum | `Space` / `Shift` | `/` |
| Star power | `X` | `.` |
| Whammy (hold on a sustain) | `↓` | `,` |
| Pause / restart / practice setup | `Esc` / `R` / `P` | |

Menus use the arrows, `Enter`, `Esc` and the mouse; text fields take keyboard input or the onscreen keyboard.
`Tab` switches Career/Bonus in setlists and hands control to player 2 in the 2P select. Two gamepads also work:
details are in [HANDOVER.md](HANDOVER.md).

## Documentation

- [HANDOVER.md](HANDOVER.md): current status, all major systems, host contract and known gaps
- [docs/TRANSLATION.md](docs/TRANSLATION.md): function-by-function translation notes
- [docs/DECOMP.md](docs/DECOMP.md): Ghidra workspace, export tools and how the decompilation was produced
- [docs/milo_ps2_format.md](docs/milo_ps2_format.md): Harmonix PS2 `.milo_ps2` container format
- [docs/milo_ps2_loader_notes.md](docs/milo_ps2_loader_notes.md): `.milo_ps2` loader notes from the executable
- [docs/milo_scene_graph.md](docs/milo_scene_graph.md): `.milo_ps2` scene-graph bodies
- [docs/milo_scene_findings.md](docs/milo_scene_findings.md): scene-graph results for UI, HUD and track screens
- [docs/milo_animation_format.md](docs/milo_animation_format.md): `.milo_ps2` animation and controller data
- [docs/milo_font_format.md](docs/milo_font_format.md): PS2 `RndFont` segments, atlases and metrics
- [docs/char_clip_format.md](docs/char_clip_format.md): character rigs and `CharClip` animation
- [docs/char_stage_findings.md](docs/char_stage_findings.md): character, band and crowd staging
- [docs/mesh_art_format.md](docs/mesh_art_format.md): the `mesh_art` section of `ui.bin`
- [docs/stage_format.md](docs/stage_format.md): live stage data, cameras and the director
- [docs/audio_sfx_integration.md](docs/audio_sfx_integration.md): whammy pitch bend, mixer and SFX event path
- [docs/sfx_audio_manifest.md](docs/sfx_audio_manifest.md): decoded SFX, crowd and tutorial audio manifest
- [docs/highway_visual_parity_plan.md](docs/highway_visual_parity_plan.md): highway, gems and HUD geometry/parity
- [docs/ui_visual_parity_plan.md](docs/ui_visual_parity_plan.md): UI screens parity plan
- [docs/multiplayer_charts.md](docs/multiplayer_charts.md): per-part and Face-Off chart splits
- [docs/tutorial_lesson_map.md](docs/tutorial_lesson_map.md): the 14 decoded training lessons
- [port/src/orig/README.md](port/src/orig/README.md): rules and index for the translated PS2 functions

## For developers

`tools/verify_port.sh` runs the Blood check, the tests without cached results, and both builds (it needs the
extracted data). `tools/capture.sh` renders frames without a window.

| Tool | What it does |
|---|---|
| `tools/build_assets.sh` | Extract the disc and run the whole asset pipeline |
| `tools/extract_ark.py` | `MAIN.HDR` + `MAIN_0.ARK` to `expanded/` |
| `tools/dtb.py` | Decode and parse the PS2 DTB metadata files |
| `tools/milo_ps2.py`, `milo_ps2_decomp.py`, `milo_scene.py` | `.milo_ps2` container, texture, scene and font decoding |
| `tools/milo_anim.py`, `milo_char.py` | `.milo_ps2` animation and character-rig decoders |
| `tools/lamp_scene.py`, `venue_anim.py` | Venue lighting scenes and authored venue animation tables |
| `tools/build_data.py` | Song tables and `charts.bin` from the song MIDIs and DTBs |
| `tools/vgs2wav.c`, `tools/build_audio.py` | VGS stems to WAV, then OGG band/guitar stems |
| `tools/build_visual_assets.py` | `ui.bin`: UI art, textures, fonts, meshes and character rigs |
| `tools/build_band.py` | `band.bin`: per-song singers, guitars and lip-sync tracks |
| `tools/build_sfx_assets.py` | SFX, crowd, menu and tutorial OGGs plus metadata |
| `tools/build_multi_data.py` | Multiplayer per-part charts (`multi_charts.bin`) and metadata |
| `tools/build_tutorial_data.py` | Tutorial charts, voice-over tables and lesson map |
| `tools/build_trackfx.py`, `build_venue_shots.py` | Track effect and camera-shot metadata |
| `tools/port_status.py`, `translation_audit.py` | Translation coverage and depth audit |
| `tools/verify_port.sh` | Blood check, tests and both builds |
| `tools/capture.sh` | Render frames headlessly for screenshots |
| `tools/wave_worktree.sh` | Isolated worktrees for parallel translation work |

Everything extracted or generated from the disc is gitignored, as are raw decompilation and data dumps. Keep it
that way.
