#!/usr/bin/env python3
"""Pack original .milo_ps2 textures into a trailing ui.bin section.

Reads embedded RndBitmap textures from the extracted disc tree
(`expanded/`, located with build_ui_assets.find_expanded()) using the
canonical decoder in tools/milo_ps2_decomp.py, and appends them to
port/assets/ui.bin (and port/web/data/ui.bin) as a new trailing
`milo_art` section AFTER the existing sections (header/fonts/logos/
status/posters/photos/surfaces/pictures). All existing sections keep
their exact bytes and offsets; this tool truncates any previous
milo_art section and re-appends it, so it is idempotent and safe to
run before or after build_visual_assets.py / build_ui_assets.py
(if ui.bin is missing, the prefix is rebuilt via build_ui_assets).

Record format (one record per unique texture, concatenated in
TEX_IDS sorted order inside the section):
    palette : 1024 bytes = 256 RGBA entries (R,G,B,A per entry,
              zero-padded past the colours actually used)
    indices : width*height 8-bit palette indices, row-major,
              top-to-bottom
There is no per-record header in the binary; milo_art_meta.blood
holds each record's byte offset, width, height and stride
(1024 + width*height) within the section.

Decoding follows milo_ps2_decomp.decode_texture: 4bpp textures are
expanded to 8-bit indices, 8bpp palette-index permutation and the
engine 7-bit -> 8-bit alpha expansion (stored*255>>7) are applied
by the decoder, so palette alphas here are already 8-bit. Each
texture's palette is rebuilt deterministically by first appearance
in row-major order (lossless: <=256 unique RGBA colours for every
4bpp/8bpp source). Textures with >256 unique colours (only the
24bpp track `mop` on this disc, 3844 colours in 64x64) are skipped
with a warning rather than quantised.

Deduplication is by content hash (SHA-256 of width/height plus the
palette+indices record), so identical decoded textures stored in
several .milo_ps2 files (brick/light2_gw wallpapers, masking tape,
score digits shared by the HUD files, ...) are stored once. The
canonical ID of a unique texture is the semantic ID of its first
occurrence in the curated source order below; every other
occurrence ID is kept as an alias in milo_art_meta.blood and
resolves to the same index via gh.miloart.tex_index.

Semantic IDs (deterministic):
  * ui/gen/<stem>.milo_ps2   -> "<stem>_<texture-stem>"
      e.g. splash_splash, main_main_box_inside, sel_venue_map1
  * hud/gen/*.milo_ps2       -> "hud_<texture-stem>"
      e.g. hud_score_0, hud_rokk_gw (a texture already starting
      with "hud_" keeps its name: hud_meter_top_glow)
  * track/gen/track.milo_ps2 -> "track_<texture-stem>"
      e.g. track_gem_green, track_smasher_add_red
  * world/<venue>/og/gen/*.milo_ps2 (curated stems only, see
    WORLD_SOURCES below) -> "world_<segment>_<texture-stem>"
      e.g. world_shared_crowd_still, world_battle_bat_battle,
      world_small1_sign_ratcellar_neon, world_arena_city_skyscrapers
    The "world_" prefix sorts after every pre-existing ID
    ("track_wood" was the previous maximum), so appending the world
    textures does not shift any existing TEX_IDS index.
  * localized eng art (ui/image/og/eng/gen/*.milo_ps2,
    hud/textures/og/eng/gen/*.milo_ps2; see LOCALIZED_SOURCES) and
    the extra curated ui/gen screens (see UI_EXTRA_SOURCES) ->
    "xloc_<file-stem>_<texture-stem>"
      e.g. xloc_loading_word_loading_word_gw,
      xloc_newspaper_logo_newspaper_logo_gw,
      xloc_setlist_top_setlist_top, xloc_you_rock_yourock,
      xloc_endgame_encore_letter, xloc_store_us_bg
    The "xloc_" prefix sorts after every "world_" ID, so appending
    these textures does not shift any existing TEX_IDS index either.
    Only the eng locale is packed: the port renders English UI text
    only (the esl/frg/... loading_word/newspaper_logo/setlist_top
    variants on the disc differ only in the word art and are not
    used by any screen). Duplicate-content occurrences (the shared
    newspaper/letter/cinderblock sheets of the win_*/cashaward/
    sponsorship screens, meta_loading's chalkboard, ...) are stored
    once and kept as aliases, exactly like the earlier sources.
  * remaining UI art (see UI_EXTRA2_SOURCES) -> "xlocz_<file-stem>_
    <texture-stem>", e.g. xlocz_soldtag_soldtag,
    xlocz_unlockvenue1_map_texas, xlocz_tut_script_tutorial_pick_up,
    xlocz_lag_syncoff_gem, xlocz_store_us_gate. The "xlocz_" prefix
    sorts after every "xloc_" ID, so appending these textures does
    not shift any existing TEX_IDS index (mesh_art indices baked
    against the older ordering stay valid). These sources get the
    smart conversion the lossless sources above do not: textures
    whose larger dimension exceeds the source's cap are box-halved
    (2x2 average) until they fit, and textures still holding >256
    RGBA colours after scaling are median-cut quantised to a
    256-colour palette (only track `mop` needs it). A texture that
    is already packed losslessly by an earlier source stays an
    alias at full resolution -- the downscaled copy is never made.
    Only the eng locale is packed (the port renders English UI
    only); the deu/esl/fre/ita word-art variants stay unpacked.
  * final art sweep (see UI_EXTRA3_SOURCES) -> "xloczz_<file-stem>_
    <texture-stem>", e.g. xloczz_tut_script_lefty_tutorial_pick_up,
    xloczz_deu_loading_word_loading_word_gw,
    xloczz_nameprof_test_bubbles,
    xloczz_hud_1p_nocam_faketrack_1, xloczz_hud_coop_rokk_gw.
    The "xloczz_" prefix sorts after every "xlocz_" ID, so existing
    TEX_IDS indices (and mesh_art indices baked against them) are
    unchanged. Same smart conversion as xlocz_: cap-downscale +
    median-cut quantise, aliasing to the full-resolution record
    when the texture was already packed losslessly. This sweep
    packs: tut_script_lefty (embedded bitmaps are pixel-identical
    to tut_script's -- the original mirrors them with mesh
    transforms, so most occurrences alias at zero pixel cost);
    the deu/esl/fre/ita localized word/logo art (loading_word,
    newspaper_logo, setlist_top, soldtag, sd_poster, you_rock;
    the original selects the locale at build/system level --
    gh2.dtb force eng, gh2_pal.dtb system language, LANGUAGES =
    eng/fre/ita/deu/esl in macros.dtb -- and each non-eng variant
    is unique pixels vs eng); nameprof's test_* name-entry sheets
    (meshes in name_test.grp on the desk); the attract-only
    hud_1p_nocam/hud_2p_nocam sheets (faketrack_1/2 + multi_hud
    frames); hud_coop/hud_blank shells (rokk_gw only, aliasing to
    hud_rokk_gw); and the remaining referenced screens (options
    backdrops game_settings/video_settings/mem_card, lag
    bars/bubble_test sheets, pscan_warning/pscan_switching,
    lefty_restart, store_back, multi_sel_character/guitar).
  * baked guitar thumbnails -> "zgtr_<use>" (zgtr_stock,
    zgtr_guitar0..23, zgtr_skin0..26): face-on renders of the
    char/og/guitars/gen/*.milo_ps2 models (tools/milo_scene.render_scene,
    shadow/fire meshes dropped, thin-axis projection) for the store
    guitar/skin rows and the HUB GUITAR select, replacing the generic
    shop poster. The "zgtr_" prefix sorts after every "xlocz_" ID, so
    appending the thumbs does not shift any existing TEX_IDS index.
    Guitar/skin -> outfit mapping comes from config/gen/store.dtb
    (row order) + config/gen/guitars.dtb (type default skin / skin
    outfit). Renders are quantised to 256 colours like the smart
    conversion above.
Texture stems are lower-cased with non-alphanumerics folded to '_'.

Generated metadata port/src/milo_art_meta.blood (committed) holds
MILO_ART_BYTES, TEX_COUNT, TEX_IDS (sorted canonical IDs),
TEX_OFFSETS/TEX_WIDTHS/TEX_HEIGHTS/TEX_STRIDES per texture, and
the ALIAS_IDS/ALIAS_INDEX tables. Game.milo_art in
port/src/state.blood must be exactly MILO_ART_BYTES long; this
tool refuses to write metadata that disagrees with it.
"""
import hashlib
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import lamp_scene
import venue_anim
import milo_ps2_decomp
import build_ui_assets as bui

ROOT = bui.ROOT
PORT = bui.PORT
PALETTE_BYTES = 1024
# Aim, not a hard cap: the curated set (incl. the localized eng +
# extra ui/gen art below) was ~16.5MB; the remaining-UI-art sources
# (UI_EXTRA2_SOURCES, downscaled/quantised) add ~3MB, the final
# sweep (UI_EXTRA3_SOURCES: lefty tutorial aliases, non-eng word art,
# nameprof test sheets, attract nocam sheets) adds ~2MB and baked
# guitar thumbnails (zgtr_*, ~1.9MB) add the rest. The hard ceiling is
# gh.Game < 40MiB (41943040) asserted in the blood tests.
MAX_SECTION_BYTES = 25_500_000

# Curated sources in priority order (first occurrence wins the
# canonical ID). UI: splash/main/career/sel_song(+quickplay)/
# loading/endgame/options/sel_difficulty/sel_venue/list_song(+2)/
# helpbar/button/stars/pause/impactor (button and pause embed no
# textures). HUD and track follow; hud.milo_ps2 comes first so the
# shared score digits take the hud_<name> canonical IDs.
UI_STEMS = [
    'splash', 'main', 'career', 'sel_song', 'sel_song_quickplay',
    'loading', 'endgame', 'options', 'sel_difficulty', 'sel_venue',
    'list_song', 'list_song2', 'helpbar', 'button', 'stars', 'pause',
    'impactor',
]
HUD_STEMS = ['hud', 'crowd_meter', 'star_meter', 'score_display',
             'streak_display']
TRACK_STEM = 'track'

# Curated world/venue textures for the gameplay stage backdrop
# (port/src/stage_art.blood). Unlike the ui/hud/track sources above,
# whole venue geom files are texture atlases for 3D meshes far too
# large to pack wholesale, so each entry names the exact texture
# stems worth keeping from one .milo_ps2 file: shared crowd/lighting/
# amp sprites plus 5-8 signature textures per venue (battle banners,
# Rat Cellar neon, Blackout op-art, RedOctane club, theatre curtains,
# festival mountains/banners, arena skyline, Stonehenge sky/stone).
# The builder fails loudly if a listed stem is absent from its file,
# so this list cannot silently rot. Content dedupe still applies.
WORLD_SOURCES = [
    # (segment, source path under expanded/, texture stems)
    ('shared', 'world/arena/og/gen/arena_geom.milo_ps2',
     ('crowd_still', 'crowd_still_2', 'crowd')),
    ('shared', 'world/battle/og/gen/battle_lighting.milo_ps2',
     ('smoke_lights', 'smoke_particles', 'flare', 'lens_fade',
      'band_shadow')),
    ('shared', 'world/big/og/gen/big_lighting.milo_ps2',
     ('spot_circle',)),
    ('shared', 'world/arena/og/gen/arena_lighting.milo_ps2',
     ('spot_glow',)),
    ('shared', 'world/theatre/og/gen/theatre_lighting.milo_ps2',
     ('lightbody',)),
    ('shared', 'world/big/og/gen/big_geom_flashpot_proxy.milo_ps2',
     ('dry_ice_particle2',)),
    ('shared', 'world/theatre/og/gen/randall_export.milo_ps2',
     ('speaker_cone',)),
    ('shared', 'world/big/og/gen/big_geom.milo_ps2',
     ('speakers',)),
    ('shared', 'world/fest/og/gen/fest_geom.milo_ps2',
     ('moon', 'mesa_boogie_amp_mip')),
    ('shared', 'world/small1/og/gen/small1_geom.milo_ps2',
     ('amp_mip',)),
    ('battle', 'world/battle/og/gen/battle_geom.milo_ps2',
     ('bat_battle', 'bat_banner01', 'bat_banner02', 'bat_amp_thor',
      'bat_lightrig01', 'bar_cinderblock2', 'bat_bleachers')),
    ('small1', 'world/small1/og/gen/small1_geom.milo_ps2',
     ('wall_bricks_black', 'sign_ratcellar_neon', 'sign_tsh',
      'sign_flaming_shot', 'web_shadow_decal_left', 'op_stagelight01')),
    ('small2', 'world/small2/og/gen/small2_geom.milo_ps2',
     ('op_wallcolor', 'op_pillar', 'op_stagefront', 'op_stagelight02',
      'orange_amp')),
    ('small2', 'world/small2/og/gen/small2_lighting.milo_ps2',
     ('neon_glow_blue',)),
    ('big', 'world/big/og/gen/big_geom.milo_ps2',
     ('redoctanelogo', 'vht_amp_mip', 'leopardskin', 'tile_dark',
      'gear_star', 'light_fixture', 'floor_plywood')),
    ('theatre', 'world/theatre/og/gen/theatre_geom.milo_ps2',
     ('curtain_round', 'curtain_trim', 'deco_wall', 'chandalier',
      'stage_floor', 'scaffold', 'krank_amp')),
    ('fest', 'world/fest/og/gen/fest_geom.milo_ps2',
     ('mountain_range', 'tree_line', 'banner03', 'side_banner01',
      'tent_flags', 'skull_neon', 'statue_fire_x1')),
    ('arena', 'world/arena/og/gen/arena_geom.milo_ps2',
     ('city_skyscrapers', 'city_hills', 'stage_bkg_sky', 'lightrig',
      'track_light_obj')),
    ('stone', 'world/stone/og/gen/stone_geom.milo_ps2',
     ('st_sky01', 'st_stone01_mip', 'st_stone02', 'st_clouds01',
      'st_wood01', 'st_grass01_mip')),
    # 3D venue geometry textures (tools/build_mesh_art.py world/*
    # scenes): every remaining embedded texture used by the meshes
    # that builder keeps for the eight baked venues, so
    # gh.scene_render can texture the original stage geometry in
    # gameplay. Stems are the embedded filenames (some meshes' Mat
    # texture names only resolve via the embedded _mip filename,
    # e.g. fest mesa amps). Content dedupe aliases shared sheets
    # (eden amps, crowd_still, mesa cabinets) across venues.
    ('battle', 'world/battle/og/gen/battle_geom.milo_ps2',
     ('bar_cinderblock', 'bar_exit', 'basketball', 'bat_amp_small_mip',
      'bat_ceiling',
      'bat_amp_thor_mip', 'bat_ballot', 'bat_basketball01', 'bat_camera',
      'bat_canbag', 'bat_case', 'bat_chx', 'bat_decor01', 'bat_door01',
      'bat_drumcase', 'bat_floornew', 'bat_grey', 'bat_lamp',
      'bat_lampsmall', 'bat_locker01', 'bat_mat01', 'bat_mat02', 'bat_pa',
      'bat_scoreboard_mip', 'bat_scoreboard_num', 'bat_skate',
      'bat_stage01', 'bat_tile', 'bballnet')),
    ('small2', 'world/small2/og/gen/small2_geom.milo_ps2',
     ('amp', 'arcade_gh', 'bathroom_door', 'canbiere', 'ducts', 'eden_amp',
      'eden_combo_cone', 'op_case', 'op_drumcase', 'op_guitarcase',
      'op_lampsmall', 'op_merchbox', 'op_merchtable', 'op_pat01_mip',
      'op_records01', 'op_stagefloor_mip', 'op_stagelight01',
      'orange_combo')),
    ('big', 'world/big/og/gen/big_geom.milo_ps2',
     ('bar_glow', 'liquor01_mip',
      'eden_amp_mip', 'eden_combo_cone_mip', 'eden_combo_mip', 'exit',
      'fan_collar', 'fan_collar_decal_nomip', 'fan_diffuse', 'fan_floor',
      'fan_wing', 'flashpot_can', 'gear_opt', 'gear_opt_small', 'glass01',
      'goldleaf02', 'greymetal01', 'iron_mip', 'light_fixture_sm',
      'metal_plates', 'metal_with_light', 'piston_glass', 'piston_head',
      'redmetal02', 'redmetal04', 'speakers', 'vht_combo_cone_mip',
      'vht_combo_mip')),
    ('theatre', 'world/theatre/og/gen/theatre_geom.milo_ps2',
     ('flame_shadow', 'flame_shadow_2', 'smoke_field_2', 'sparkle',
      'statue_smoke',
      'column_decor', 'devil_horns256', 'dome', 'drummer_block256',
      'eden_amp', 'eden_combo', 'eden_combo_cone', 'faces_map256',
      'fist_hand256', 'globe', 'guitar256', 'invisible', 'krank_combo',
      'krank_combo_cone', 'land_mass256', 'molding256', 'pilar_base',
      'pointing_hand256', 'rock_ball', 'speakers', 'spike', 'spike2',
      'stage_case', 'stage_female256', 'stage_male256', 'stage_wall',
      'statue_map256', 'wall_trim')),
    ('fest', 'world/fest/og/gen/fest_geom.milo_ps2',
     ('statue_smoke',
      'angel_body', 'angel_head', 'angel_wing', 'brushed_steel_02', 'bus',
      'cliff05_mip', 'crypt_crack', 'dark_shingles', 'dry_ice',
      'dry_ice_plane', 'eyes', 'eyes_other', 'gargoyle_body',
      'gargoyle_face', 'grave_light', 'gravestones_skull_mip',
      'gravetower', 'green_coal', 'lightbody', 'lightrif_mip',
      'mesa_boogie_amp_mip', 'mesa_boogie_bass_amp_mip',
      'mesa_boogie_bass_combo_mip', 'mesa_boogie_combo_cone_mip',
      'mesa_boogie_combo_mip', 'metal_rusty_mip', 'metal_strip',
      'rising_souls02', 'scaffold_mip', 'side_banner02', 'side_banner03',
      'stage_dark', 'stone_block', 'stone_column_mip', 'stone_plain',
      'stone_wall', 'tent_back01', 'tent_back02', 'zombie_body256',
      'zombie_hand256', 'zombie_head256')),
    ('arena', 'world/arena/og/gen/arena_geom.milo_ps2',
     ('bigbeam01', 'crowd', 'mushroom_cloud',
      'amp_mip', 'blackmetal01', 'chainlink_nomip', 'city_brownstones',
      'city_brownstones_lights', 'city_church', 'city_customs',
      'city_neon', 'coplight', 'eden_amp', 'eden_combo_cone',
      'frame_work_mip', 'glow_j', 'grim_arm_right_lower',
      'grim_arm_right_upper', 'grim_head', 'grim_jaw', 'grim_scythe_hand',
      'grim_torso_lower', 'grim_torso_upper', 'lava_green', 'lava_orange',
      'randall_combo_cone', 'randallv2_amp', 'razor_wire_nomip',
      'searchlight', 'squid', 'stage_bkg_clouds', 'street_asphalt',
      'street_asphalt_crack', 'street_props_mip', 'street_whitepaint',
      'street_yellowpaint_2', 'suite', 'taxi_sides', 'taxi_tops')),
    ('small1', 'world/small1/og/gen/small1_geom.milo_ps2',
     ('barrel_biohazard', 'bass_amp', 'bathroom_wall', 'beer_bottle_2',
      'crow', 'eden_amp', 'eden_combo_cone', 'floor_cables_pedal',
      'floor_cables_straight', 'floor_plywood', 'graffiti_01',
      'light_beam', 'light_hanging_nomip', 'line6_amp', 'line6_combo',
      'metal_painted_black', 'metal_riveted', 'rat', 'rug', 'rug2',
      'spider', 'spider_back_glow', 'spider_light_decal', 'statue_smoke',
      'tv_back', 'wall_bricks_posters', 'wall_tunnel_plain',
      'wall_tunnel_stripes', 'web_gradient', 'web_lights')),
    ('stone', 'world/stone/og/gen/stone_geom.milo_ps2',
     ('amp_monitors', 'crowd_still', 'mesa_boogie_amp_mip',
      'mesa_boogie_bass_amp_mip', 'mesa_boogie_bass_combo',
      'mesa_boogie_combo', 'st_ampcone01', 'st_flowers01', 'st_rockolet',
      'st_speak01', 'st_wires', 'st_wood02', 'ufo01')),
]

# Textures of the remaining stage geometry the moving cameras can see
# (tools/build_mesh_art.py packs every mesh a venue shows). Box-halved
# to WORLD_STAGE_CAP so Game stays within its size limit.
WORLD_STAGE_CAP = 64
WORLD_STAGE_SOURCES = [
    ('battle', 'world/battle/og/gen/battle_geom.milo_ps2',
     ('bat_champions', 'bat_divider', 'bat_lockerroom', 'bat_mascot',
     'bat_nilbog', 'bat_poster01_mip', 'bat_poster02_mip',
     'bat_poster03_mip', 'upstate',)),
    ('small2', 'world/small2/og/gen/small2_geom.milo_ps2',
     ('invisible', 'juke', 'op_barwindow', 'op_buttons01', 'op_door01',
     'op_exit', 'op_glowgreen', 'op_glowred', 'op_opart_mip',
     'op_poster02', 'op_posters', 'op_setlist', 'op_shirt01', 'op_shirt02',
     'speaker_cone',)),
    ('big', 'world/big/og/gen/big_geom.milo_ps2',
     ('bottomfloorwall_r', 'cables_elbow_a_nomip', 'cables_elbow_b_nomip',
     'cables_straight_a_nomip', 'cables_straight_b_nomip', 'cushion01',
     'darktop', 'fan_hole', 'gear_anarchy', 'gear_bolt', 'gear_bull',
     'gear_hand', 'gear_skull', 'gear_snake', 'glow02', 'glow_j',
     'goldleaf', 'goldleaf03', 'speaker_cone_mip',)),
    ('theatre', 'world/theatre/og/gen/theatre_geom.milo_ps2',
     ('cables', 'flame_orange', 'flame_red', 'railing', 'sconce_ray',
     'speaker_cone',)),
    ('fest', 'world/fest/og/gen/fest_geom.milo_ps2',
     ('amp_mip', 'banner04', 'banner_cs', 'banner_emg', 'banner_vault',
     'crypt_explosion_flash', 'crypt_explosion_lines', 'crypt_glow_back',
     'crypt_glow_front', 'grassy_mip', 'green_flame_1', 'green_flame_2',
     'moon', 'motocross_map_128', 'pipe', 'ramp_ply', 'skeleton_hand',
     'speaker_cone_mip', 'tarp_blue', 'tent_cloth_blue', 'tent_cloth_red',
     'white_van', 'white_van_fake',)),
    ('arena', 'world/arena/og/gen/arena_geom.milo_ps2',
     ('amp_speaker_cone_mip', 'city_customs_lights', 'city_fin1_lights_a',
     'city_fin1_lights_b', 'city_fin1_lights_c', 'city_jh_lights_a',
     'city_jh_lights_b', 'city_jh_lights_c', 'city_neon_lights',
     'city_pru_lights_a', 'city_pru_lights_b', 'city_pru_lights_c',
     'city_searchlight', 'cop_car_light_glow', 'cop_car_sides',
     'cop_car_top', 'crowd_still', 'crowd_still_2', 'spot_beam',
     'street_chalk',)),
    ('small1', 'world/small1/og/gen/small1_geom.milo_ps2',
     ('amp_mip', 'bar_cup', 'bar_stool', 'barrel_fire_center', 'bottles',
     'chainlink_nomip', 'concrete', 'concrete_edge', 'exit', 'flight_02',
     'floor_cables_elbow', 'fridge', 'glass_broken_01',
     'jack_bottle_b_mip', 'jack_bottle_mip',
     'sign_flaming_shot_glow_decal', 'sign_ratcellar_02',
     'sign_ratcellar_neon_glow', 'sign_yuck_bottle',
     'sign_yuck_bottle_glow', 'speaker_cone', 'tap', 'tv_bad_colorbar',
     'tv_bad_grey_lines', 'tv_bad_snow_2', 'tv_bad_target', 'tv_border',
     'tv_broken', 'tv_good_ad_guy_1', 'tv_good_anarchy', 'tv_good_bomb_bg',
     'tv_good_bomb_big', 'tv_good_bomb_small', 'tv_good_city_fire_1',
     'tv_good_nuke', 'tv_good_rocker_1', 'tv_static',)),
    ('stone', 'world/stone/og/gen/stone_geom.milo_ps2',
     ('moon', 'speaker_cone_mip',)),
]

LAMP_CAP = 32
LAMP_FIRE_CAP = 64
# Screen frames and the textures of other animated venue meshes.
SCREEN_CAP = 128
ANIM_CAP = 64

# Localized eng text-art (the screens' word/logo art lives in these
# external image milos, NOT embedded in the ui/gen scene milos that
# reference them: loading_word_gw/gw2.tex in loading_word.milo_ps2,
# newspaper_logo_gw.tex in newspaper_logo.milo_ps2, setlist_top.tex
# in setlist_top.milo_ps2, youwin/lourock art in you_rock.milo_ps2).
# These are white alpha stencils (loading/newspaper) or grey paper
# art (setlist_top) whose texels the screens tint to suit their
# ground (cream/gold on the chalkboard, dark ink on newsprint).
# Canonical locale is eng (the port's only UI language); the
# esl/frg/deu/... variants of the same files stay unpacked.
# soldtag.milo_ps2's full 512x256 tag is mostly blank tag stock, so
# only its soldsticker_01 crop is packed.
LOCALIZED_SOURCES = [
    # (file stem for the xloc_ id, path under expanded/, stems|None)
    ('loading_word', 'ui/image/og/eng/gen/loading_word.milo_ps2', None),
    ('newspaper_logo', 'ui/image/og/eng/gen/newspaper_logo.milo_ps2', None),
    ('setlist_top', 'ui/image/og/eng/gen/setlist_top.milo_ps2', None),
    ('soldtag', 'ui/image/og/eng/gen/soldtag.milo_ps2',
     ('soldsticker_01',)),
    ('sd_poster', 'ui/image/og/eng/gen/sd_poster.milo_ps2', None),
    ('you_rock', 'hud/textures/og/eng/gen/you_rock.milo_ps2', None),
]

# Extra curated ui/gen screens whose art the port's screens can
# actually show (results/stats, venue select, practice, training,
# options, store notice, bonus/credits). Inventory notes (from a
# full decode pass over expanded/ui/gen + the eng image milos):
#   * meta_loading's chalkboard is byte-identical to
#     loading.milo's (loading_chalkboard) -> alias only.
#   * win_easy/medium/hard/expert and cashaward share the endgame
#     newspaper + letter + cinderblock/tape sheets; their only new
#     texture is win_*'s skull_gw. Packing all five files therefore
#     costs ~39KB of new pixels plus aliases.
#   * sponsorship1..8 each add one white-stencil sponsor _gw logo
#     (ernieball in 1 and 9); the *_pic amp/product photos are
#     noisy greyscale shots that read badly at results size and
#     stay unpacked, as does sponsorship9 (a re-issue of 1).
#   * unlockvenue1..7 map sheets (map_* 66-132KB each, ~20 unique)
#     stay unpacked: venue select already shows the sel_venue map
#     panels, and the per-screen vehicle (the van/plane that drives
#     the unlock route) is the signature unlock art. The city-name
#     _gw stencils and film_matte_gw matte likewise stay unpacked.
#   * tut_script's 38 lesson graphics (3.4MB: hands/pick/whammy/tune
#     frame sequences) stay unpacked except the three stills the
#     training detail panel shows; the port has no in-song tutorial
#     overlay for the frame sequences to play in.
#   * highscore's hs_wall backs the options Manage Band stats panel
#     (the closest surface to the original name-entry wall); the
#     urinal/handle/hinge hardware belongs to the unimplemented
#     name-entry screen and stays unpacked. complete's gunsho
#     campaign poster likewise has no screen (career hub already
#     uses career_gunsho_bottom) and stays unpacked.
#   * practice_panel's two room shots back the practice setup/HUD;
#     practice_sel_section's deez and practice_selpart's part_kimura
#     posters belong to the original's separate section/part select
#     screens (the port's combined setup uses practice_space1), and
#     practice_end/pause_lose_tex's fancy corner + practice_export's
#     curtain stay unpacked. pract_pause/credits/list_credits/lose/
#     picture/store_bought/tut_pause embed NO textures at all.
#   * receipt.milo's reciept_gw is a monospace glyph stencil (the
#     port's font_art receipt face already covers it), and
#     bonus_material's paul thumbnail belongs to the unimplemented
#     bonus-video playback; only mediaposter is packed (bonus
#     screen backdrop). chooseprof/nameprof (profile screens),
#     sel_character/sel_guitar (character/guitar select shells) and
#     the endgame_encore backstage/encorepaper walls have no port
#     screen surface and stay unpacked.
#   * endgame_stats_multi repeats endgame_stats' printerpapers
#     exactly, so only endgame_stats is listed.
# Every stem below was verified <=256 unique RGBA colours, so no
# source in this list is skipped by _record_from_rgba.
UI_EXTRA_SOURCES = [
    # (file stem, path under expanded/, texture stems|None)
    ('meta_loading', 'ui/gen/meta_loading.milo_ps2', ('chalkboard',)),
    ('endgame_encore', 'ui/gen/endgame_encore.milo_ps2', ('letter',)),
    ('endgame_stats', 'ui/gen/endgame_stats.milo_ps2',
     ('printerpaper1', 'printerpaper2')),
    ('win_easy', 'ui/gen/win_easy.milo_ps2', None),
    ('win_medium', 'ui/gen/win_medium.milo_ps2', None),
    ('win_hard', 'ui/gen/win_hard.milo_ps2', None),
    ('win_expert', 'ui/gen/win_expert.milo_ps2', None),
    ('cashaward', 'ui/gen/cashaward.milo_ps2', ('letter', 'newspaper')),
    ('unlockvenue1', 'ui/gen/unlockvenue1.milo_ps2', ('vehicle1',)),
    ('unlockvenue2', 'ui/gen/unlockvenue2.milo_ps2', ('vehicle2',)),
    ('unlockvenue3', 'ui/gen/unlockvenue3.milo_ps2', ('vehicle3',)),
    ('unlockvenue4', 'ui/gen/unlockvenue4.milo_ps2', ('vehicle4',)),
    ('unlockvenue5', 'ui/gen/unlockvenue5.milo_ps2', ('vehicle5',)),
    ('unlockvenue6', 'ui/gen/unlockvenue6.milo_ps2', ('vehicle6',)),
    ('unlockvenue7', 'ui/gen/unlockvenue7.milo_ps2', ('vehicle7',)),
    ('sponsorship1', 'ui/gen/sponsorship1.milo_ps2', ('ernieball_gw',)),
    ('sponsorship2', 'ui/gen/sponsorship2.milo_ps2', ('line6',)),
    ('sponsorship3', 'ui/gen/sponsorship3.milo_ps2', ('orange_gw',)),
    ('sponsorship4', 'ui/gen/sponsorship4.milo_ps2', ('vht_gw',)),
    ('sponsorship5', 'ui/gen/sponsorship5.milo_ps2', ('krank_gw',)),
    ('sponsorship6', 'ui/gen/sponsorship6.milo_ps2', ('mesaboogie_gw',)),
    ('sponsorship7', 'ui/gen/sponsorship7.milo_ps2', ('randall_gw',)),
    ('sponsorship8', 'ui/gen/sponsorship8.milo_ps2', ('boss_gw',)),
    ('store', 'ui/gen/store.milo_ps2', ('us_bg', 'us_open')),
    ('store_video', 'ui/gen/store_video.milo_ps2', None),
    ('tutorials', 'ui/gen/tutorials.milo_ps2', ('tutorials',)),
    ('tut_script', 'ui/gen/tut_script.milo_ps2',
     ('tutorial_guitar', 'tutorial_arrow', 'tutorial_guitar_hands_green')),
    ('highscore', 'ui/gen/highscore.milo_ps2', ('hs_wall',)),
    ('practice_panel', 'ui/gen/practice_panel.milo_ps2', None),
    ('bonus_material', 'ui/gen/bonus_material.milo_ps2', ('mediaposter',)),
    ('checkbox', 'ui/gen/checkbox.milo_ps2', None),
    ('slider', 'ui/gen/slider.milo_ps2', ('slider_base_gw', 'slider_knob')),
]

# Remaining UI art, packed with the smart conversion described in
# the module docstring (box-halve while max(w,h) > cap, then
# median-cut quantise if still >256 colours). Cap 256 keeps hero
# art displayed large/opaque at the best size the budget allows;
# cap 128 is for faint washes, small thumbnails and sheets whose
# port display slot is <=128px. A full decode inventory of
# expanded/ui/gen + hud/gen found these previously-unpacked files;
# deliberately NOT packed here: the font glyph sheets (*_gw atlases
# of the impactor/blockletters/... fonts, already in font_art) and
# sel_venue_temp (temp screen). tut_script_lefty, the
# bars/bubble_test calibration sheets, hud_1p_nocam/hud_2p_nocam,
# nameprof's test_* sheets and the non-eng localized word art are
# packed by the final sweep below (UI_EXTRA3_SOURCES).
# Files embedding no textures at all (unlock_bass, unlock_guitar,
# selpart0, seldiff0, char_multi, guitar_display) need no entry.
# unlock_profaceoff / endgame_stats_multi / seldiff_bg / selpart1 /
# seldiff1 embed only already-packed textures, so listing them
# costs aliases only.
UI_EXTRA2_SOURCES = [
    # (file stem, path under expanded/, texture stems|None, max-dim cap)
    ('soldtag', 'ui/image/og/eng/gen/soldtag.milo_ps2',
     ('soldtag',), 256),
    ('unlockvenue1', 'ui/gen/unlockvenue1.milo_ps2', None, 128),
    ('unlockvenue2', 'ui/gen/unlockvenue2.milo_ps2', None, 128),
    ('unlockvenue3', 'ui/gen/unlockvenue3.milo_ps2', None, 128),
    ('unlockvenue4', 'ui/gen/unlockvenue4.milo_ps2', None, 128),
    ('unlockvenue5', 'ui/gen/unlockvenue5.milo_ps2', None, 128),
    ('unlockvenue6', 'ui/gen/unlockvenue6.milo_ps2', None, 128),
    ('unlockvenue7', 'ui/gen/unlockvenue7.milo_ps2', None, 128),
    ('sponsorship1', 'ui/gen/sponsorship1.milo_ps2',
     ('ernieball_strings1', 'ernieball_strings2'), 128),
    ('sponsorship2', 'ui/gen/sponsorship2.milo_ps2', ('line6_pic',), 128),
    ('sponsorship3', 'ui/gen/sponsorship3.milo_ps2', ('orange_pic',), 128),
    ('sponsorship4', 'ui/gen/sponsorship4.milo_ps2', ('vht_pic',), 128),
    ('sponsorship5', 'ui/gen/sponsorship5.milo_ps2', ('krank_pic',), 128),
    ('sponsorship6', 'ui/gen/sponsorship6.milo_ps2',
     ('mesaboogie_pic',), 128),
    ('sponsorship7', 'ui/gen/sponsorship7.milo_ps2', ('randall_pic',), 128),
    ('tut_script', 'ui/gen/tut_script.milo_ps2', None, 256),
    ('highscore', 'ui/gen/highscore.milo_ps2', None, 128),
    ('complete', 'ui/gen/complete.milo_ps2', None, 256),
    ('endgame_encore', 'ui/gen/endgame_encore.milo_ps2', None, 256),
    ('cashaward', 'ui/gen/cashaward.milo_ps2', ('backstage',), 256),
    ('practice_sel_section', 'ui/gen/practice_sel_section.milo_ps2',
     None, 128),
    ('practice_selpart', 'ui/gen/practice_selpart.milo_ps2', None, 128),
    ('practice_end', 'ui/gen/practice_end.milo_ps2', None, 128),
    ('practice_export', 'ui/gen/practice_export.milo_ps2', None, 128),
    ('picture_endgame', 'ui/gen/picture_endgame.milo_ps2', None, 256),
    ('picture_venue', 'ui/gen/picture_venue.milo_ps2', None, 128),
    ('receipt', 'ui/gen/receipt.milo_ps2', None, 128),
    ('bonus_material', 'ui/gen/bonus_material.milo_ps2',
     ('paul', 'maskingtape2'), 128),
    ('chooseprof', 'ui/gen/chooseprof.milo_ps2', None, 128),
    ('manage_band', 'ui/gen/manage_band.milo_ps2', None, 128),
    ('sel_character', 'ui/gen/sel_character.milo_ps2', None, 256),
    ('sel_guitar', 'ui/gen/sel_guitar.milo_ps2', None, 256),
    ('lag', 'ui/gen/lag.milo_ps2', None, 128),
    ('store', 'ui/gen/store.milo_ps2', None, 128),
    ('store_cd', 'ui/gen/store_cd.milo_ps2', None, 128),
    ('data_settings', 'ui/gen/data_settings.milo_ps2', None, 128),
    ('dialog', 'ui/gen/dialog.milo_ps2', None, 256),
    ('guitar_help', 'ui/gen/guitar_help.milo_ps2', None, 128),
    ('training', 'ui/gen/training.milo_ps2', None, 256),
    ('sel_speed', 'ui/gen/sel_speed.milo_ps2', None, 128),
    ('sel_diff_practice', 'ui/gen/sel_diff_practice.milo_ps2', None, 128),
    ('selpart_bg', 'ui/gen/selpart_bg.milo_ps2', None, 128),
    ('multi', 'ui/gen/multi.milo_ps2', None, 128),
    ('multi_compete', 'ui/gen/multi_compete.milo_ps2', None, 256),
    ('multi_compete_coop', 'ui/gen/multi_compete_coop.milo_ps2', None, 256),
    ('multi_compete_fo', 'ui/gen/multi_compete_fo.milo_ps2', None, 256),
    ('multi_char_outfit1', 'ui/gen/multi_char_outfit1.milo_ps2',
     ('skulloverlay',), 128),
    ('activision_splash', 'ui/gen/activision_splash.milo_ps2', None, 256),
    ('harmonix_splash', 'ui/gen/harmonix_splash.milo_ps2', None, 256),
    ('pub_splash', 'ui/gen/pub_splash.milo_ps2', None, 256),
    ('textentry', 'ui/gen/textentry.milo_ps2', None, 256),
    ('slider', 'ui/gen/slider.milo_ps2', ('help_circ',), 256),
    ('unlock_profaceoff', 'ui/gen/unlock_profaceoff.milo_ps2', None, 256),
    ('endgame_stats_multi', 'ui/gen/endgame_stats_multi.milo_ps2',
     None, 256),
    ('seldiff_bg', 'ui/gen/seldiff_bg.milo_ps2', None, 256),
    ('selpart1', 'ui/gen/selpart1.milo_ps2', None, 256),
    ('seldiff1', 'ui/gen/seldiff1.milo_ps2', None, 256),
    ('coop_crowd_meter', 'hud/gen/coop_crowd_meter.milo_ps2', None, 128),
    ('coop_score', 'hud/gen/coop_score.milo_ps2', None, 128),
    ('coop_star', 'hud/gen/coop_star.milo_ps2', None, 128),
    ('coop_streak_display', 'hud/gen/coop_streak_display.milo_ps2',
     None, 128),
    ('hud_vs', 'hud/gen/hud_vs.milo_ps2', ('star_meter_shadow',), 256),
    # track mop (24bpp, 3844 colours): median-cut quantised via the
    # localized2 path so the lossless track source keeps skipping
    # it and no existing track_* index shifts.
    ('trackmop', 'track/gen/track.milo_ps2', ('mop',), 256),
]

# Final art sweep (smart conversion like UI_EXTRA2_SOURCES; the
# "xloczz_" prefix sorts after every "xlocz_" ID so no existing
# TEX_IDS index shifts). Verified on disc:
#   * tut_script_lefty's embedded bitmaps are pixel-identical to
#     tut_script's (decoded RGBA compared texel-for-texel): the
#     original mirrors the frames with scene mesh transforms, not
#     mirrored textures. Packing it therefore aliases almost every
#     occurrence to the righty record at zero pixel cost and gives
#     the lefty IDs a resolvable home; the port flips the blit when
#     lefty flip is on (gh.miloart.draw_tex_flip).
#   * Every non-eng localized variant differs from eng in pixels
#     (except fre newspaper_logo, which aliases to eng), so each
#     language costs its downscaled word art once.
#   * nameprof's desk/pencil/light texels are already packed from
#     chooseprof/manage_band; only the test_* sheets that make up
#     the name-entry test paper (name_test.grp meshes) are new.
#   * hud_2p_nocam shares every texture with hud_1p_nocam except
#     faketrack_2; hud_coop/hud_blank embed only rokk_gw (alias);
#     hud_sp's outline aliases to hud_outline.
UI_EXTRA3_SOURCES = [
    # (file stem, path under expanded/, texture stems|None, max-dim cap)
    ('tut_script_lefty', 'ui/gen/tut_script_lefty.milo_ps2', None, 256),
    ('nameprof', 'ui/gen/nameprof.milo_ps2',
     ('test_bubbles', 'test_top', 'test_right1', 'test_right2',
      'test_right3'), 256),
    ('hud_1p_nocam', 'hud/gen/hud_1p_nocam.milo_ps2', None, 128),
    ('hud_2p_nocam', 'hud/gen/hud_2p_nocam.milo_ps2', None, 128),
    ('hud_coop', 'hud/gen/hud_coop.milo_ps2', None, 128),
    ('hud_blank', 'hud/gen/hud_blank.milo_ps2', None, 128),
    ('hud_sp', 'hud/gen/hud_sp.milo_ps2', ('outline',), 128),
    ('video_settings', 'ui/gen/video_settings.milo_ps2',
     ('videosettings',), 128),
    ('game_settings', 'ui/gen/game_settings.milo_ps2',
     ('audiovideo',), 128),
    ('mem_card', 'ui/gen/mem_card.milo_ps2', ('datasettings',), 128),
    ('bars', 'ui/gen/bars.milo_ps2', None, 128),
    ('bubble_test', 'ui/gen/bubble_test.milo_ps2', None, 128),
    ('pscan_warning', 'ui/gen/pscan_warning.milo_ps2', None, 256),
    ('pscan_switching', 'ui/gen/pscan_switching.milo_ps2', None, 256),
    ('lefty_restart', 'ui/gen/lefty_restart.milo_ps2', None, 128),
    ('store_back', 'ui/gen/store_back.milo_ps2', None, 128),
    ('multi_sel_character', 'ui/gen/multi_sel_character.milo_ps2',
     ('mcs_wall', 'ready_gw', 'highlightglow_gw'), 128),
    ('multi_sel_guitar', 'ui/gen/multi_sel_guitar.milo_ps2', None, 128),
    ('multi_char_outfit2', 'ui/gen/multi_char_outfit2.milo_ps2',
     None, 128),
    # Non-English localized word/logo art (ui/image/og/<lang>/gen +
    # hud/textures/og/<lang>/gen you_rock). LANGUAGES order in
    # macros.dtb is eng/fre/ita/deu/esl; gh2.dtb force-locks eng
    # (NTSC) while gh2_pal.dtb leaves the system language in charge.
]
for _lang in ('deu', 'esl', 'fre', 'ita'):
    UI_EXTRA3_SOURCES += [
        (f'{_lang}_loading_word',
         f'ui/image/og/{_lang}/gen/loading_word.milo_ps2', None, 128),
        (f'{_lang}_newspaper_logo',
         f'ui/image/og/{_lang}/gen/newspaper_logo.milo_ps2', None, 256),
        (f'{_lang}_setlist_top',
         f'ui/image/og/{_lang}/gen/setlist_top.milo_ps2', None, 256),
        (f'{_lang}_soldtag',
         f'ui/image/og/{_lang}/gen/soldtag.milo_ps2', None, 256),
        (f'{_lang}_sd_poster',
         f'ui/image/og/{_lang}/gen/sd_poster.milo_ps2', None, 256),
        (f'{_lang}_you_rock',
         f'hud/textures/og/{_lang}/gen/you_rock.milo_ps2', None, 256),
    ]


# The gems and rings are over-lit in the original, which a vertex colour
# capped at 1.0 cannot reproduce. Factors measured against the PS2 picture.
BRIGHTER = {'track_gem': 1.5, 'track_now_ring': 1.4}


def _sanitize(name):
    stem = os.path.splitext(os.path.basename(name))[0].lower()
    return re.sub(r'[^a-z0-9]+', '_', stem).strip('_')


def _qualified_id(category, file_stem, tex_filename):
    base = _sanitize(tex_filename)
    if category == 'ui':
        return f'{file_stem}_{base}'
    if category == 'hud':
        return base if base.startswith('hud_') else f'hud_{base}'
    if category in ('world', 'lamp'):
        return f'world_{file_stem}_{base}'
    if category == 'anim':
        return f'zzanim_{file_stem}_{base}'
    if category == 'localized':
        return f'xloc_{file_stem}_{base}'
    if category == 'localized2':
        return f'xlocz_{file_stem}_{base}'
    if category == 'localized3':
        return f'xloczz_{file_stem}_{base}'
    return f'track_{base}'


def _median_cut_palette(colours, max_colours=256):
    """Deterministic median-cut palette for [(rgba_bytes, count)].

    Splits the box with the widest channel range at its
    count-weighted median until `max_colours` boxes remain; each
    box contributes its count-weighted average colour. Returns a
    list of RGBA 4-tuples in box order."""
    boxes = [list(colours)]
    while len(boxes) < max_colours:
        best_i, best_range, best_ch = -1, -1, 0
        for i, box in enumerate(boxes):
            if len(box) < 2:
                continue
            for ch in range(4):
                vals = [c[ch] for c, _n in box]
                rng = max(vals) - min(vals)
                if rng > best_range:
                    best_i, best_range, best_ch = i, rng, ch
        if best_i < 0 or best_range <= 0:
            break
        box = sorted(boxes[best_i], key=lambda cn: (cn[0][best_ch], cn[0]))
        total = sum(n for _c, n in box)
        acc, split = 0, 1
        for j, (_c, n) in enumerate(box):
            acc += n
            if acc * 2 >= total:
                split = min(len(box) - 1, j + 1)
                break
        boxes[best_i:best_i + 1] = [box[:split], box[split:]]
    palette = []
    for box in boxes:
        total = sum(n for _c, n in box)
        avg = tuple(
            sum(c[ch] * n for c, n in box) // total for ch in range(4))
        palette.append(avg)
    return palette


def _record_from_rgba(width, height, rgba, quantize=False):
    """(palette+indices record bytes) or None if >256 RGBA colours
    and `quantize` is off. With quantize on, >256-colour textures
    are median-cut to a 256-colour palette (nearest-colour map)."""
    counts = {}
    for i in range(width * height):
        colour = rgba[i * 4:(i + 1) * 4]
        counts[colour] = counts.get(colour, 0) + 1
    if len(counts) > 256 and not quantize:
        return None
    if len(counts) <= 256:
        palette = []
        index_of = {}
        indices = bytearray(width * height)
        # First-appearance order (the historical lossless layout).
        for i in range(width * height):
            colour = rgba[i * 4:(i + 1) * 4]
            idx = index_of.get(colour)
            if idx is None:
                idx = len(palette)
                index_of[colour] = idx
                palette.append(colour)
            indices[i] = idx
    else:
        items = [(bytes(c), n) for c, n in counts.items()]
        palette_rgba = _median_cut_palette(items)
        palette = [bytes(p) for p in palette_rgba]
        index_of = {}
        for colour in counts:
            best_i, best_d = 0, None
            for pi, p in enumerate(palette_rgba):
                d = sum((colour[ch] - p[ch]) ** 2 for ch in range(4))
                if best_d is None or d < best_d:
                    best_i, best_d = pi, d
            index_of[colour] = best_i
        indices = bytearray(width * height)
        for i in range(width * height):
            indices[i] = index_of[rgba[i * 4:(i + 1) * 4]]
    pal = b''.join(palette)
    pal += b'\x00' * (PALETTE_BYTES - len(pal))
    return pal + bytes(indices)


def _downscale_rgba(width, height, rgba, cap):
    """Box-halve (2x2 average) while max(width, height) > cap.
    Odd trailing row/column (not expected on this disc, whose
    texture dims are powers of two) is dropped by the halving."""
    while max(width, height) > cap and width >= 2 and height >= 2:
        nw, nh = width // 2, height // 2
        out = bytearray(nw * nh * 4)
        for y in range(nh):
            for x in range(nw):
                dst = (y * nw + x) * 4
                acc = [0, 0, 0, 0]
                for dy in (0, 1):
                    for dx in (0, 1):
                        src = ((2 * y + dy) * width + 2 * x + dx) * 4
                        for ch in range(4):
                            acc[ch] += rgba[src + ch]
                for ch in range(4):
                    out[dst + ch] = acc[ch] // 4
        width, height, rgba = nw, nh, bytes(out)
    return width, height, rgba



# ---- baked guitar thumbnails (zgtr_*) --------------------------------------

GUITAR_THUMB_W = 256
GUITAR_THUMB_H = 160


def _store_thumb_occurrences(expanded):
    """[(qid, outfit_stem)] for stock + store guitars + store skins."""
    import dtb as dtb_mod
    cfg = os.path.join(expanded, 'config', 'gen')
    store_items = dtb_mod.parse(open(os.path.join(cfg, 'store.dtb'), 'rb').read())
    cats = {}
    for it in store_items:
        ch = it[1]
        cats[ch[0][1]] = [e[1][0][1] for e in ch[1:]]
    guitars = dtb_mod.parse(open(os.path.join(cfg, 'guitars.dtb'), 'rb').read())
    default_outfit = {}
    skin_outfit = {}
    for it in guitars:
        ch = it[1]
        gtype = ch[0][1]
        skins = None
        for f in ch[1:]:
            if f[0] == 'parent' and f[1] and f[1][0] == ('str', 'skins'):
                skins = f[1][1:]
                break
        if skins:
            lst = []
            for sk in skins:
                skin_name = sk[1][0][1]
                outfit = None
                for sf in sk[1][1:]:
                    if sf[0] == 'parent' and sf[1] and sf[1][0] == ('str', 'outfit'):
                        outfit = sf[1][1][1]
                if outfit:
                    lst.append((skin_name, outfit))
                    skin_outfit[skin_name] = outfit
            if lst:
                default_outfit[gtype] = lst[0][1]
        if gtype not in default_outfit:
            # Reward guitars carry no skins in guitars.dtb (require
            # tour_passed/tour_5_star only); their model file is the
            # type name minus the _reward suffix (fish_reward -> fish).
            default_outfit[gtype] = gtype[:-7] if gtype.endswith('_reward') else gtype
    occ = [('zgtr_stock', default_outfit['lespaul'])]
    for i, gname in enumerate(cats['guitar']):
        if gname not in default_outfit:
            raise RuntimeError(f'store guitar {gname} has no guitars.dtb outfit')
        occ.append((f'zgtr_guitar{i}', default_outfit[gname]))
    for i, sname in enumerate(cats['skin']):
        if sname not in skin_outfit:
            raise RuntimeError(f'store skin {sname} has no guitars.dtb outfit')
        occ.append((f'zgtr_skin{i}', skin_outfit[sname]))
    return occ


def _render_guitar_thumb(expanded, outfit_stem):
    """Face-on 256x160 RGBA render of one char/og/guitars model.

    The guitar milos author their face in different planes (stock/
    store guitars lie in X/Y, reward guitars in X/Z), so project
    along the thinnest world axis. Shadow and fire-effect meshes are
    dropped (they are stage dressing, not the product shot)."""
    import tempfile
    import milo_scene
    path = os.path.join(expanded, 'char', 'og', 'guitars', 'gen',
                        f'{outfit_stem}.milo_ps2')
    if not os.path.isfile(path):
        raise RuntimeError(f'guitar thumb model missing: {path}')
    scene = milo_scene.parse_scene(path)
    scene['objects'] = [o for o in scene['objects']
                        if not (o['type'] == 'Mesh' and
                                ('shadow' in o['name'].lower() or
                                 'fire' in o['name'].lower()))]
    pts = []
    for m in scene['objects']:
        if m['type'] == 'Mesh':
            pts.extend(m.get('_world_pts') or [])
    if not pts:
        raise RuntimeError(f'guitar thumb {outfit_stem}: no mesh points')
    ext = [max(p[a] for p in pts) - min(p[a] for p in pts) for a in range(3)]
    thin = ext.index(min(ext))
    for m in scene['objects']:
        if m['type'] == 'Mesh' and m.get('_world_pts'):
            if thin == 2:      # face in X/Y: screen (x, y), depth -z
                m['_world_pts'] = [(p[0], -p[2], p[1]) for p in m['_world_pts']]
            elif thin == 0:    # face in Y/Z: screen (y, z), depth -x
                m['_world_pts'] = [(p[1], -p[0], p[2]) for p in m['_world_pts']]
            # thin == 1: face in X/Z already (renderer native view)
    fd, tmp = tempfile.mkstemp(suffix='.png')
    os.close(fd)
    try:
        milo_scene.render_scene(scene, tmp, width=GUITAR_THUMB_W,
                                height=GUITAR_THUMB_H, bounds='auto')
        from PIL import Image
        img = Image.open(tmp).convert('RGBA')
    finally:
        os.unlink(tmp)
    return img.size[0], img.size[1], img.tobytes()

# Menu art the port draws keeps its disc size; the per-source caps below
# only shrink art that is packed but not shown, the many tutorial frames
# (drawn small), test sheets and the languages the menus do not offer yet.
SHOWN_CAP = 512
KEEP_CAP = re.compile(r'xloczz?_(tut_script|bars|bubble_test|pscan|hud|coop|deu|esl|fre|ita)_')


def _shown_ids():
    """Texture ids that port/src names as string literals."""
    ids = set()
    for name in os.listdir(os.path.join(PORT, 'src')):
        if name.endswith('.blood') and not name.endswith('_meta.blood'):
            with open(os.path.join(PORT, 'src', name)) as fh:
                ids.update(re.findall(r'"(xloczz?_[a-z0-9_]+)"', fh.read()))
    return ids


def collect(expanded):
    """Decode the curated set. Returns (unique, aliases, skipped, occ).

    unique: dicts {id, width, height, record} in first-occurrence order
    aliases: {alias_id: unique_id}
    skipped: [(qualified_id, width, height, bits)]
    occ: number of packed occurrences (before dedupe)
    """
    # (category, stem, relpath, allowed stems|None, max-dim cap|None);
    # cap is None for the lossless sources, an int for the
    # smart-conversion (localized2) sources.
    sources = (
        [('ui', stem, f'ui/gen/{stem}.milo_ps2', None, None)
         for stem in UI_STEMS]
        + [('hud', stem, f'hud/gen/{stem}.milo_ps2', None, None)
           for stem in HUD_STEMS]
        + [('track', TRACK_STEM, f'track/gen/{TRACK_STEM}.milo_ps2',
            None, None)]
        + [('world', segment, rel, stems, None)
           for segment, rel, stems in WORLD_SOURCES]
        + [('localized', stem, rel, stems, None)
           for stem, rel, stems in LOCALIZED_SOURCES]
        + [('localized', stem, rel, stems, None)
           for stem, rel, stems in UI_EXTRA_SOURCES]
        + [('localized2', stem, rel, stems, cap)
           for stem, rel, stems, cap in UI_EXTRA2_SOURCES]
        + [('localized3', stem, rel, stems, cap)
           for stem, rel, stems, cap in UI_EXTRA3_SOURCES]
        + [('world', segment, rel, stems, WORLD_STAGE_CAP)
           for segment, rel, stems in WORLD_STAGE_SOURCES]
    )
    # The lighting scenes' lamp, flare and fire art: small on screen, so
    # capped hard; a sheet already packed above is shared.
    sources += [('lamp', venue, f'world/{venue}/og/gen/{venue}_lighting.milo_ps2',
                 lamp_scene.texture_stems(venue), LAMP_CAP)
                for venue in lamp_scene.VENUES]
    # Each file once a venue, at the first (largest) cap that asks for it.
    for venue in venue_anim.VENUES:
        light = f'world/{venue}/og/gen/{venue}_lighting.milo_ps2'
        geom = f'world/{venue}/og/gen/{venue}_geom.milo_ps2'
        wanted = []
        for kind in venue_anim.KINDS:
            frames, plain = venue_anim.textures(venue, kind)
            rel = f'world/{venue}/og/gen/{venue}_{kind}.milo_ps2'
            wanted += [(rel, {_sanitize(f) for f in frames}, SCREEN_CAP),
                       (rel, {_sanitize(f) for f in plain}, ANIM_CAP)]
        wanted += [(geom, set(lamp_scene.shared_texture_stems(venue)), ANIM_CAP),
                   (light, set(lamp_scene.animated_texture_stems(venue)), LAMP_CAP)]
        taken = set()
        for rel, stems, cap in wanted:
            if stems - taken:
                sources.append(('anim', venue, rel, tuple(sorted(stems - taken)), cap))
                taken |= stems
    unique_by_hash = {}
    id_owner = {}  # qualified id -> content hash
    aliases = {}
    skipped = []
    occurrences = 0

    def add_record(qid, width, height, record, src_desc):
        nonlocal occurrences
        occurrences += 1
        digest = hashlib.sha256(
            struct.pack('<II', width, height) + record).digest()
        entry = unique_by_hash.get(digest)
        if entry is None:
            entry = {'id': qid, 'width': width, 'height': height,
                     'record': record}
            unique_by_hash[digest] = entry
        if qid in id_owner and id_owner[qid] != digest:
            # Same semantic ID, different pixels: disambiguate
            # deterministically instead of silently merging.
            n = 2
            while f'{qid}_{n}' in id_owner:
                n += 1
            qid = f'{qid}_{n}'
            print(f'warning: duplicate semantic id disambiguated '
                  f'to {qid} ({src_desc})')
        id_owner[qid] = digest
        if qid != entry['id']:
            aliases[qid] = entry['id']
    shown = _shown_ids()
    for category, stem, rel, allowed, cap in sources:
        path = os.path.join(expanded, *rel.split('/'))
        if not os.path.isfile(path):
            raise RuntimeError(f'curated milo source missing: {path}')
        with open(path, 'rb') as fh:
            stream, _info = milo_ps2_decomp.decompress_outer(fh.read())
        found = set()
        for tex in milo_ps2_decomp.scan_textures(stream):
            if not tex['embedded']:
                continue
            if allowed is not None and \
                    _sanitize(tex['filename']) not in allowed:
                continue
            found.add(_sanitize(tex['filename']))
            qid = _qualified_id(category, stem, tex['filename'])
            if category == 'lamp':
                if qid in id_owner:
                    continue
                cap = LAMP_FIRE_CAP if _sanitize(tex['filename']).startswith('fire0') else LAMP_CAP
            width, height, rgba = milo_ps2_decomp.decode_texture(stream, tex, 0)
            if qid in BRIGHTER:
                rgba = bytes(b if i % 4 == 3 else min(255, int(b * BRIGHTER[qid]))
                             for i, b in enumerate(rgba))
            record = _record_from_rgba(width, height, rgba)
            if category.startswith('localized') and qid in shown and not KEEP_CAP.match(qid):
                cap = SHOWN_CAP
            if cap is not None:
                # Smart conversion (localized2 only): a texture
                # already packed losslessly above aliases to the
                # full-resolution record; only new content over
                # the cap is downscaled (and quantised if needed).
                already = record is not None and hashlib.sha256(
                    struct.pack('<II', width, height) + record
                ).digest() in unique_by_hash
                if not already and max(width, height) > cap:
                    width, height, rgba = _downscale_rgba(
                        width, height, rgba, cap)
                    record = _record_from_rgba(
                        width, height, rgba, quantize=True)
                elif record is None:
                    record = _record_from_rgba(
                        width, height, rgba, quantize=True)
            if record is None:
                skipped.append((qid, width, height, tex['bits']))
                continue
            add_record(qid, width, height, record, path)
        if allowed is not None:
            missing = sorted(set(allowed) - found)
            if missing:
                raise RuntimeError(
                    f'curated textures missing from {path}: {missing}')
            packed = {qid for qid, _w, _h, _b in skipped}
            dropped = sorted(
                _qualified_id(category, stem, s) for s in allowed
                if _qualified_id(category, stem, s) in packed)
            if dropped:
                raise RuntimeError(
                    f'curated textures skipped (>256 colours) '
                    f'in {path}: {dropped}')
    # Baked guitar thumbnails (zgtr_*): rendered face-on from the
    # char/og/guitars models (see _render_guitar_thumb). Renders are
    # cached per outfit model; identical renders dedupe to aliases.
    thumb_cache = {}
    for qid, outfit_stem in _store_thumb_occurrences(expanded):
        if outfit_stem not in thumb_cache:
            w, h, rgba = _render_guitar_thumb(expanded, outfit_stem)
            thumb_cache[outfit_stem] = (w, h, rgba)
        w, h, rgba = thumb_cache[outfit_stem]
        record = _record_from_rgba(w, h, rgba, quantize=True)
        if record is None:
            raise RuntimeError(f'guitar thumb {qid} failed to quantise')
        add_record(qid, w, h, record, f'guitar thumb {outfit_stem}')
    return list(unique_by_hash.values()), aliases, skipped, occurrences


def _parse_const(path, name):
    m = re.search(rf'pub const {name}: u\w+ = (\d+)', open(path).read())
    if not m:
        raise RuntimeError(f'missing {name} in {path}')
    return int(m.group(1))


def prefix_layout():
    """Byte length of everything before the milo_art section in ui.bin."""
    font_meta = os.path.join(PORT, 'src/font_meta.blood')
    visual_meta = os.path.join(PORT, 'src/visual_meta.blood')
    logo_count = _parse_const(font_meta, 'LOGO_COUNT')
    status_count = _parse_const(font_meta, 'STATUS_COUNT')
    poster_count = _parse_const(font_meta, 'POSTER_COUNT')
    visual_bytes = _parse_const(visual_meta, 'VISUAL_BYTES')
    logo_bytes = logo_count * bui.LOGO_SIZE * bui.LOGO_SIZE * 4
    status_bytes = status_count * bui.STATUS_W * bui.STATUS_H * 4
    poster_bytes = poster_count * bui.POSTER_W * bui.POSTER_H * 4
    prefix = 20 + bui.ATLAS_W * bui.ATLAS_H + logo_bytes + status_bytes \
        + poster_bytes + visual_bytes
    return prefix


def ensure_prefix():
    """Return (prefix_bytes, prefix_len) for ui.bin, rebuilding if needed."""
    ui_path = os.path.join(PORT, 'assets/ui.bin')
    prefix_len = prefix_layout()
    if not (os.path.isfile(ui_path) and os.path.getsize(ui_path) >= prefix_len):
        bui.main()
        prefix_len = prefix_layout()
    with open(ui_path, 'rb') as fh:
        data = fh.read(prefix_len)
    if len(data) != prefix_len:
        raise RuntimeError(f'{ui_path} shorter than expected prefix '
                           f'{prefix_len} bytes')
    if data[:4] != b'GHUI':
        raise RuntimeError(f'{ui_path} does not start with GHUI header')
    return data, prefix_len


def _fmt_u64_array(name, vals):
    lines = [f'pub const {name}: [u64; {len(vals)}] = [']
    for i in range(0, len(vals), 8):
        lines.append('    ' + ', '.join(f'{v}u64' for v in vals[i:i + 8]) + ',')
    lines.append(']')
    return lines


def _fmt_u32_array(name, vals):
    lines = [f'pub const {name}: [u32; {len(vals)}] = [']
    for i in range(0, len(vals), 16):
        lines.append('    ' + ', '.join(f'{v}u32' for v in vals[i:i + 16]) + ',')
    lines.append(']')
    return lines


def write_meta(sorted_unique, aliases, skipped, file_offset):
    offsets, strides, total = [], [], 0
    for entry in sorted_unique:
        strides.append(len(entry['record']))
        offsets.append(total)
        total += len(entry['record'])
    index_of = {e['id']: i for i, e in enumerate(sorted_unique)}
    alias_ids = sorted(aliases)
    lines = ['namespace milo_art_meta', '']
    lines.append('// Generated by tools/build_milo_art.py from the original')
    lines.append('// .milo_ps2 textures via tools/milo_ps2_decomp.py. Do not')
    lines.append('// edit by hand. Layout: one record per unique texture in')
    lines.append('// TEX_IDS sorted order; each record is a 1024-byte RGBA')
    lines.append('// palette (256 entries, zero-padded) followed by')
    lines.append('// width*height 8-bit palette indices (row-major).')
    lines.append('// TEX_OFFSETS[i] is the record (palette) offset within')
    lines.append('// the milo_art section; pixels start at +PALETTE_BYTES.')
    lines.append('// ALIAS_IDS resolve duplicate-content occurrence ids')
    lines.append('// (e.g. main_brick) to their canonical TEX_IDS index.')
    for qid, w, h, bits in skipped:
        lines.append(f'// skipped (>256 colours): {qid} {w}x{h} {bits}bpp')
    lines.append('')
    lines.append(f'pub const MILO_ART_BYTES: u64 = {total}u64')
    lines.append(f'pub const MILO_ART_FILE_OFFSET: u64 = {file_offset}u64')
    lines.append(f'pub const PALETTE_BYTES: u64 = {PALETTE_BYTES}u64')
    lines.append(f'pub const PIXEL_OFFSET: u64 = {PALETTE_BYTES}u64')
    lines.append(f'pub const TEX_COUNT: u64 = {len(sorted_unique)}u64')
    lines.append(f'pub const ALIAS_COUNT: u64 = {len(alias_ids)}u64')
    lines.append(f'pub const TEX_IDS: [str; {len(sorted_unique)}] = [')
    for entry in sorted_unique:
        lines.append(f'    "{entry["id"]}"')
    lines.append(']')
    lines += _fmt_u64_array('TEX_OFFSETS', offsets)
    lines += _fmt_u32_array('TEX_WIDTHS', [e['width'] for e in sorted_unique])
    lines += _fmt_u32_array('TEX_HEIGHTS', [e['height'] for e in sorted_unique])
    lines += _fmt_u64_array('TEX_STRIDES', strides)
    lines.append(f'pub const ALIAS_IDS: [str; {len(alias_ids)}] = [')
    for aid in alias_ids:
        lines.append(f'    "{aid}"')
    lines.append(']')
    lines += _fmt_u32_array('ALIAS_INDEX',
                            [index_of[aliases[a]] for a in alias_ids])
    path = os.path.join(PORT, 'src/milo_art_meta.blood')
    with open(path, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    return total


def _check_state_size(total):
    src_path = os.path.join(PORT, 'src/state.blood')
    m = re.search(r'milo_art: \[u8; (\d+)\]', open(src_path).read())
    if not m:
        raise RuntimeError('Game.milo_art not found in port/src/state.blood; '
                           'append pub milo_art: [u8; N] there first')
    if int(m.group(1)) != total:
        raise RuntimeError(
            f'Game.milo_art holds {m.group(1)} bytes but the packed '
            f'milo_art section is {total}; update state.blood to match')


def main():
    expanded = bui.find_expanded()
    unique, aliases, skipped, occurrences = collect(expanded)
    sorted_unique = sorted(unique, key=lambda e: e['id'])
    section = b''.join(e['record'] for e in sorted_unique)
    if len(section) > MAX_SECTION_BYTES:
        print(f'warning: milo_art section {len(section)} bytes exceeds '
              f'aim of {MAX_SECTION_BYTES}')
    _check_state_size(len(section))
    prefix, prefix_len = ensure_prefix()
    total = write_meta(sorted_unique, aliases, skipped, prefix_len)
    assert total == len(section)
    out = prefix + section
    for rel in ('assets/ui.bin', 'web/data/ui.bin'):
        dest = os.path.join(PORT, *rel.split('/'))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, 'wb') as fh:
            fh.write(out)
    print('milo_art', len(section), 'bytes,', len(sorted_unique),
          'unique textures from', occurrences, 'occurrences,',
          len(aliases), 'aliases,', len(skipped), 'skipped',
          f'({", ".join(s[0] for s in skipped) or "none"})',
          '| ui.bin', len(out), 'prefix', prefix_len,
          'milo at', prefix_len, '| expanded', expanded)


if __name__ == '__main__':
    main()
