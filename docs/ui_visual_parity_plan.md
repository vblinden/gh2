# GH2 PS2 UI → Blood port: visual parity plan

Machine-readable companion (generated locally, not shipped because it holds the
original locale text): `docs/ui_visual_data.json` (all venues, 64 songs with
logo/tip/preview/quickplay outfit, locale strings, panel/widget inventories,
asset dimensions, constants). This file is the implementer's checklist — you
should not need to re-read the DTBs.

## 0. Method and the one hard limitation (read first)

Parsed with `tools/dtb.py` (`parse()` + `as_dict()`): PS2 LCG decrypt, tags
0=int, 1=float, 2/4–9/0x12/0x20–0x24=str, 0x10/0x11/0x13=parent.

Files read: `expanded/ui/gen/{splash,main,career,quickplay,loading,endgame,lose,
pause,options,hud_panel,hud_budget,track_panel,ui_objects,ui,init,game,defaults,
config,practice,multiplayer,manage_bands}.dtb`,
`expanded/config/gen/{campaign,objects,modes,songs,track_graphics,track,scoring,
player,tips}.dtb`, `expanded/hud/gen/hud_objects.dtb`,
`expanded/ui/eng/gen/locale.dtb`, plus image inventories under
`expanded/ui/image/**` and `expanded/track/surfaces/**` (dimensions verified
with PIL) and the current Blood UI in `port/src/game.blood`,
`port/src/draw.blood`, `port/src/state.blood`, `tools/build_ui_assets.py`.

**Limitation that bounds everything below:** original `*.milo_ps2` scenes
(splash/main/career/sel_song/loading/endgame/pause/HUD/track, 151 files in
`ui/gen` alone) are encrypted/undecoded in this repo
(`HANDOVER.md`: “Original PS2 `.milo_ps2` UI scenes and textures are
encrypted/undecoded”). DTBs give panel/widget **names**, scripts, focus,
helpbar bindings, constants and animation periods — but **no pixel
positions/sizes/colours of Milo meshes**. So “original composition” below =
widget tree + strings + assets + flow + animation, with every concrete x/y
below marked *port placement proposal* for the 960×540 framebuffer
(`port/src/state.blood:3` `SCR_W=960, SCR_H=540`), not a read-out of PS2 pixels.
True pixel parity requires a Milo decryptor first (P2, §11).

**Path correction:** `expanded/config/gen/ui_objects.dtb` does not exist.
The real type files are `expanded/ui/gen/ui_objects.dtb`
(`UIPicture`/`BandButton`/`BandLabel`/`UIList` types) and
`expanded/hud/gen/hud_objects.dtb`; `config/gen/objects.dtb` is just includes
of `../ui/ui_objects.dta` + `../hud/hud_objects.dtb`.

**Two mapping corrections to the task brief (evidence in §1–2):**

1. Track surfaces are **not** venue-keyed. Their 19 stems are exactly the
   character **outfit** symbols; the 20th, `rosewood`, is the
   practice/tutorial override (`modes.dtb track_surface_override`).
2. `photo_*`/`status_*` stems are **character/outfit/skin**, not venue/tier.
   Campaign “status” is a separate 0–9 progression
   (`status_0..9` = NEW KID … GUITAR GOD, `campaign.dtb status_awards`).
   Current `status_sprite_for_venue()` in Blood is a proxy, not the original rule.

## 1. Asset inventory (verified dimensions)

### 1.1 Character photos — 76 files, 128×128 paletted BMP

`expanded/ui/image/og/photo_<stem>_keep.bmp`, all 128×128 mode `P`.

Naming rule (inferred from stems + `status_*`/outfit symbols in `ui.dtb`;
no open DTB *generates* a `photo_` string except the `UIPicture` default
`photo_metal10`):

- Two-outfit characters (8 each): `photo_<band><1|2><skin0-3>` —
  alterna, deathmetal, glam, goth, metal, punk, rock, rockabill.
  E.g. `photo_punk10` = punk outfit 1 skin 0, `photo_punk23` = outfit 2 skin 3.
- `photo_classic0..3`, `photo_grim0..3` (4 each): single-outfit, digit = skin.
- `photo_funk10..13` (4): funk outfit 1 only, skins 0–3. No funk outfit 2.

Characters list itself is in `ui.dtb`: `CHARACTERS =
[punk, alterna, glam, goth, metal, rockabill, rock, deathmetal, classic]`
(+ `funk1`, `grim` in `LOAD_CHARACTERS`).

**Likely usage:** character-select / band-photo picture slots
(`UIPicture` `.pic` meshes, texture swapped per Milo instance — the slot
assignment lives in encrypted Milos, so per-screen slot is *not* derivable).
**Not packed in the port yet** (`ui.bin` has only fonts/logos/status/posters).

### 1.2 Status renders — 19 files, 128×256 RGBA

`expanded/ui/image/status_<outfit>_keep.png`: alterna10/20, deathmetal10/20,
glam10/20, goth10/20, metal10/20, punk10/20, rock10/20, rockabill10/20 (16) +
`classic0`, `funk10`, `grim0` (3) = **19**. No `funk20`.

**Usage (DTB-decidable part):** `endgame.dtb` `status_panel` loads
`sponsorship<status+1>.milo` (sprint of campaign status) and fills
`sponsor_cash.lbl`/`sponsor_amount.lbl` from `new_status_award`. I.e. the
render shown is keyed by **selected outfit × campaign status**, inside
`sponsorship1..9.milo`. The port packs all 19 (`status_art`, 64×128 cells)
but selects by venue — see §11 P0-2.

Current Blood indices (sorted glob order, `font_meta.STATUS_IDS`):
alterna10=0, alterna20=1, classic0=2, deathmetal10=3, deathmetal20=4,
funk10=5, glam10=6, glam20=7, goth10=8, goth20=9, grim0=10, metal10=11,
metal20=12, punk10=13, punk20=14, rock10=15, rock20=16, rockabill10=17,
rockabill20=18.

### 1.3 Band logos — 24 files, 256×256 RGBA (`ui/image/og/us_logo_<id>_keep.png`)

22 song logos (arterialblack, collide, elephantbones, fallofpangea, ftk,
gemini, jordan, ladylightning, laughtrack, lesstalkmorerokk, mrfixit,
newblack, onefortheroad, parasite, radiumeyes, rawdog, redlottery, six,
soybomb, thelightthatblinds, xstream, yeswecan) + `generic` + `metalocalypse`.

- Career songs have **no** logo file → placeholder is `us_logo_generic`
  (also the `UIPicture` “Store CD” default and Blood poster sprite 6).
- **Thunderhorse / Trogdor have no logo file.** `career.dtb`:
  `STORE_SONG_GENERIC_LOGO = {thunderhorse: trogdor}`, but no
  `us_logo_trogdor` ships either → both fall back to generic. Blood already
  encodes this (`LOGO_OF = 65535` for both, `songs_meta.blood`).
- `metalocalypse` logo ships but no song uses it as its logo slot; port packs
  it as poster sprite 7. Treat as brand art, not a song logo.

Store DTB rule (exact): `song_logos.pic <- "ui/image/og/us_logo_" +
(if song in STORE_SONG_GENERIC_LOGO then "generic" else song) + "_keep.png"`.

### 1.4 Posters — 6 shop + 6 US, all 256×256 RGBA

`ui/image/shop_{character,guitar,outfit,skin,song,video}_poster_keep.png`
and `ui/image/og/us_poster_<same categories>_keep.png`.
Store DTB rule: `st_poster.pic <- "ui/image/og/us_poster_<category>_keep.png"`.
Port packs the *shop_* set (+ generic/metalocalypse logos) as 8×64×64 poster
sprites, indices 0=character,1=guitar,2=outfit,3=skin,4=song,5=video,
6=generic,7=metalocalypse. Note the port chose `shop_*`; DTB store screen
uses `us_poster_*`. Difference is untested visually — pick one set
consistently (P1).

### 1.5 Picture templates (`ui_objects.dtb` `UIPicture` types)

| Type | Milo | Mesh | Default texture |
|---|---|---|---|
| (default) | `picture.milo` | `picture.mesh` | `image/picture_keep.png` |
| Venue | `picture_venue.milo` | `picture_venue.mesh` | `image/picture_venue_keep.png` |
| End Game | `picture_endgame.milo` | `picture_endgame.mesh` | `image/og/photo_metal10_keep.bmp` |
| Char Select Alterna | `picture.milo` | `pic_char_sel.mesh` | `image/char_select_alterna.png` (file not in tree) |
| Store CD | `store_cd.milo` | `store_cd.mesh` | `image/og/us_logo_generic_keep.png` |

`picture_keep.png` and `picture_venue_keep.png` are **byte-identical**
64×64 placeholders (same md5) — the real texture is per-instance in the Milo.
Only DTB-decidable assignments are the store ones in §1.3/1.4. The single
explicit photo default (`photo_metal10` for End Game) proves photos *are*
picture-slot textures, but which screen shows which photo is in the Milos.

### 1.6 Track surfaces — 20 files, 128×256 paletted BMP (`track/surfaces/*_keep.bmp`)

Stems = outfits: alterna1/2, classic, deathmetal1/2, funk1, glam1/2, goth1/2,
grim, metal1/2, punk1/2, rock1/2, rockabill1/2 (**19**, exactly `ui.dtb`
`LOAD_CHARACTERS`) + `rosewood`.

**Rule (corrected):** surface ← selected character outfit;
`modes.dtb`: practice and tutorial set `track_surface_override = "rosewood"`.
No DTB maps venue→surface. Quickplay default outfit per song is in
`songs.dtb` `quickplay.character_outfit` (JSON `songs[].quickplay`).
**Not packed/rendered in the port** — highway is a flat dark trap today.

### 1.7 Locale text art (encrypted Milos, roles from names/DTB refs)

`ui/image/og/<lang>/gen/{loading_word,newspaper_logo,sd_poster,setlist_top,
soldtag}.milo_ps2` (eng + deu/esl/fre/ita). Roles: `loading_word.grp` is
animated in `loading.dtb`; others are by-name: setlist header (song list),
newspaper logo (endgame headline), sold tag (store), SD poster. Content is
Milo mesh text — undecodable here; recreate typographically (Helvetica-black
family, §3) until a Milo decoder exists.

`hud/textures/og/<lang>/gen/you_rock.milo_ps2` — “you rock” HUD text artDemo.

## 2. Venue / song mapping (exact)

Venues in campaign order (`campaign.dtb order`, locale display + setlist header):

| # | key | display (`locale[<key>]`) | setlist header (`song_header_<key>`) | career songs (5) |
|---|---|---|---|---|
| 0 | battle | Battle of the Bands | 1. Opening Licks | shoutatthedevil, mother, surrender, woman, tonightimgonna |
| 1 | small1 | The Rat Cellar | 2. Amp-Warmers | strutter, heartshapedbox, messageinabottle, youreallygotme, carryonwayward |
| 2 | small2 | The Blackout Bar | 3. String Snappers | monkeywrench, thembones, searchanddestroy, tattooedloveboys, warpigs |
| 3 | big | RedOctane Club | 4. Thrash and Burn | cherrypie, whowasinmyroom, girlfriend, cantyouhearme, sweetchild |
| 4 | theatre | Rock City Theater | 5. Return of the Shred | killinginthenameof, johnthefisherman, freya, badreputation, lastchild |
| 5 | fest | Vans Warped Tour | 6. Relentless Riffs | crazyonyou, trippinonahole, rockthistown, jessica, stop |
| 6 | arena | The Arena | 7. Furious Fretwork | madhouse, carrymehome, laidtorest, psychobilly, yyz |
| 7 | stone | Stonehenge | 8. Face-Melters | beastandtheharlot, institutionalized, misirlou, hangar18, freebird |

Bonus header: `song_header_store = "Bonus Tracks"`. Port order (must keep):
career 0–39 as above, bonus 40–63 in `songs.dtb` order (arterialblack …
yeswecan) — already encoded in `songs_meta.blood` and replicated in JSON
`venues[]`/`songs[]` (asserted equal to `IDS` during generation).

Venue-select facts (`career.dtb SEL_VENUE_SCREEN_HANDLERS`): buttons
`sv_<venue>.btn` (sv_battle … sv_stone), map `venue_anims.grp` frame =
venue_index+1, scroll animated over `VENUE_MAP_SCROLL_SEC = 0.3` s, locked
venues disabled via `campaign.is_unlocked`.

Quickplay stage per song comes from `songs.dtb quickplay.venue`
(JSON `songs[].quickplay`): e.g. arterialblack→big, collide→small1,
ftk→battle, lesstalkmorerokk→small2, parasite→arena, thunderhorse→fest,
trogdor→small2, xstream→big, yeswecan→small1. Note this is the *stage*
the song is staged in during quickplay attract/quickplay defaults, not a
career grouping (bonus songs are not in the 8-venue career order).

## 3. Cross-cutting original systems

**HelpBar** (`splash.dtb` creates `HelpBarPanel helpbar`, `helpbar.milo`):
explicit constants `max_labels=4, max_buttons=4, button_spacing=35,
strumbar_spacing=70, text_spacing=30` (Milo units, not proven px).
Bindings are per-screen `default {fret1, fret2, strum}` → locale keys
`help_continue=CONTINUE, help_back=BACK, help_updown=UP/DOWN, help_start=START,
help_select, help_confirm, help_cancel, help_accept, help_retry, help_onoff,
help_adjvol, help_adjsync, help_nextletter, help_deleteletter, help_buyitem,
help_skins`. Most screens: fret1=CONTINUE, fret2=BACK, strum=UP/DOWN.
Audio settings and store build the helpbar *dynamically* per focus
(`options.dtb`, `career.dtb update_helpbar`) — replicate that pattern rather
than a fixed footer string. **Current Blood has no helpbar at all** — menus
use invented keyboard footer text (`game.blood:1306`).

**Buttons** (`ui_objects.dtb BandButton` type defaults — per-instance Milo
may override): normal `pack_color(1,0,0)`, focused `(0,1,0)`, disabled
`(0.3,0.3,0.3)`, selecting `(1,1,1)`, `focus_scale=1.05` (grows X&Z on
focus), `focus_jitter_interval=0.0` default. Implement focused-button
scale-up + tint as the *system* focus language (§8).

**Fonts:** `ui_objects.dtb BandLabel` lists 19 `.txt` fonts (impactor,
impactor2, impactor_mtv, cutout, postertype, hand, oldenglish, rokk, serif,
stars, tapeworm, tapewormscreen, dyingmarker, rockletters, clarendon,
helveticablack, helveticathin, impact, blockletters, blockletters_fill,
helveticablackcondensed, receipt, gunsho); matching `*.milo_ps2` font meshes
in `ui/gen`. Per-widget assignment is in encrypted Milos.
`tools/build_ui_assets.py` already chose Helvetica-black/condensed →
Liberation Sans Narrow Bold (fallback DejaVu Sans Bold), sizes
[14,18,24,32,44,60] = Blood `size_idx` 0–5. Keep that; assign: headlines/
wordmark/opening-licks headers = impactor/blockletters feel (use largest
sizes), body/list = helveticablack, stats receipt = receipt font feel.
Do not claim exact per-widget fonts.

**Animation constants found in DTBs:** splash view 3.333 s loop range 0–100;
attract after 60 s (`DELAY_BEFORE_ATTRACT_SEC`, attract song = Expert
quickplay random career song); loading groups `animate_forever_30fps`;
venue map scroll 0.3 s; HUD `meters_slide_in.view` on enter,
`METER_END_FRAME=480`, `WIN_MESSAGE_SECS=3`; track `TRACK_END_FRAME=1920`;
encore Free-Bird moves 3×0.15 s at 30 fps; unlock-venue anim 3 s range 0–200;
song-list scroll repeat (`sel_song_panel`: hold 500 ms, repeat 80 ms);
`FADE_LENGTH_SEC=2`, `ATTRACT_LENGTH_SEC=120`.

## 4. Title / splash

**Original** (`splash.dtb`): screen flow is
`cut_scene_screen` (plays `intro.pss` movie, `allow_back=FALSE`) →
if profiles exist `splash_screen` else `guitar_help_screen`
(`guitar_help.milo`: “USING THE GUITAR CONTROLLER”, plug-in/strap text,
Continue=(Green), Back=(Red), START, Up/Down=(Strum Bar), steps 1/2/3 Bang Head).
`splash_panel` (`splash.milo`): `splash.view` animated 3.333 s loop,
`splash_legal.view` shown, any button → `main_screen` (+ `button_select` cue),
60 s idle → attract mode (song picked by `campaign.pick_attract_song`,
Expert quickplay). Strings: `splash_anybutton="PRESS ANY BUTTON TO
BEGIN"`, `splash_legal` = 3-line legal (RedOctane TM/© 2006…, Activision
trademark sentence…, “Game code © 2005-2006 Harmonix…”).

**Current Blood** (`draw_title game.blood:1152-1179`, phase 0):
procedural stage background, layered gold “GUITAR HERO II” (size5), red pick
badge “II”, “BLOOD REWORK”, guitar-poster sprite left + rock10 status right,
blinking “PRESS START”, and a **one-line truncated ASCII legal** — missing
the Activision sentence and line breaks. No cut-scene, no guitar-help, no
attract, no 3.333 s splash-view loop (uses an ad-hoc bob).

**Parity checklist (port proposals in 960×540):**
- [ ] Replace legal with full 3-line text (wrap to ~700 px, size 0, bottom centre y≈492–528).
- [ ] “PRESS ANY BUTTON TO BEGIN” exact string (port says PRESS START) — blinking is a reasonable equivalent of splash.view motion; keep blink or slow bob on a 3.33 s period.
- [ ] Keep poster/status framing only as placeholder until `splash.milo` art is decodable; do not present the guitar poster/rock10 pairing as original.
- [ ] (P2) Cut-scene attract + guitar-help screens if boot flow is ever made faithful.

## 5. Main menu, career hub, difficulty, venue select

**Original flow** (all separate `GHScreen`s — Blood collapses them into one):

1. `main_screen` (`main.dtb`, `main.milo`): buttons `main_career.btn`,
   `main_quickspin.btn` (**default focus**), `main_multiplayer.btn`
   (disabled if no 2nd controller), `main_tutorial.btn` (focused instead if
   guitar connected and tutorials not done), `main_options.btn`; cheat
   message label `mm_msg.lbl`. Helpbar: CONTINUE + UP/DOWN.
2. Career: `chooseprof_screen`/`nameprof_screen` (8 band slots,
   `manage_bands.dtb MAX_NUM_PROFILES=8`) → `sel_difficulty_screen`
   (`sel_diff_career.milo`: `sd_diff1..4.btn`, per-difficulty status labels
   `sd_easy/med/hard/expert_status.lbl` ← `campaign.get_status_progress`,
   locale `sd_title="select tour difficulty"`, `sd_help="SELECT YOUR
   DIFFICULTY"`, status format `(X OF X SONGS)`) → if new band:
   `sel_character_new_screen` → `career_screen` hub (`career.milo`):
   focus `cm_letsrock.btn`; buttons `cm_letsrock/cm_hero/cm_guitar/cm_store`
   (store disabled on Easy); labels `cm_char` (FEATURING), `cm_guitar`
   (PLAYING THE), `cm_guitar_skin`, `cm_band`, `cm_cash`+`cm_cash_title`
   (hidden on Easy), `cm_score`, `cm_career` (difficulty symbol).
   New-campaign cash moment: `tour_start_screen` (`sponsorship1.milo`,
   `sponsor_cash.lbl`/`sponsor_amount.lbl`, hidden on Easy).
3. `sel_venue_screen` (`sel_venue.milo`): 8 `sv_<venue>.btn` (§2), map
   `venue_anims.grp`, SELECT VENUE locale, locked venues disabled.
4. Quickplay: `qp_selsong_screen` → `qp_diff_screen` (`sel_difficulty.milo`,
   difficulty **after** song) → `set_quickplay` → loading.

**Current Blood:** no main menu, no hub, no venue screen, no separate
difficulty screen. Phase 1 is one combined list: tabs CAREER/BONUS
(`game.blood:1191-1196`), invented left panel (logo/status/now-selecting/
title/artist/venue/difficulty chips/PLAY), 8-row list, keyboard footer.

**Parity checklist:**
- [ ] (P1) Insert a real main-menu phase: 5 text buttons exactly as named,
  default focus on QUICK PLAY (`main_quickspin`), focus scale 1.05 + green
  tint (§3), helpbar CONTINUE/UP-DOWN. Career/Multiplayer/Tutorial/Options
  can route to stubs, but the *screen* must exist.
- [ ] (P1) Career hub screen with the 8 `cm_*` labels/buttons above before
  venue select; Easy hides cash + disables store.
- [ ] (P1) Venue screen: 8 venue buttons with §2 display names, current-venue
  map marker (frame = index+1), locked venues greyed; 0.3 s scroll tween.
- [ ] (P1) Difficulty as its own screen in both flows (career:
  before character; quickplay: after song), with 4 status progress labels.
- [ ] Keep Blood's combined list only as the *song-list* screen (§6), not as
  a substitute for the screens above.

## 6. Song list (career & quickplay) — the setlist

**Original** (`career.dtb sel_song_panel`, `sel_song.milo` /
`sel_song_quickplay.milo`, list type in `ui_objects.dtb UIList`):

- Widget `ss_song.lst`, provider `song_provider` (career vs quickplay flag),
  focus on the list, scroll hold 500 ms / repeat 80 ms, preview starts on
  focus change (`song_preview`), meta-music stops on exit.
- List element (exact, both `list_song.milo` and `list_song2.milo`):
  `header.txt | list.txt | stars.txt | stars_gold.mesh | score.txt |
  checkmark.mesh | blurb.txt`, providers
  `header | text | stars | stars_gold_5.mat | scores | checkmark.mat | blurb`.
  So a row is: optional **header row**, song title, star review (grey +
  gold-5 mesh), best score, completion checkmark, locked blurb.
  There is **no separate artist element** — if artist appears in-row it is
  inside the provider `text` (encrypted Milo/C++); treat Blood's per-row
  artist line as invented and do not add it to the row.
- Header rows are the §2 `song_header_*` strings (career: 8 venue headers;
  bonus/store: “Bonus Tracks”). `sel_song.view` frame =
  selected_pos + num_headers (scroll offset accounts for header rows).
- Locked-row blurbs (locale): `song_current_venue="Beat %i/4 songs to
  continue"`, `song_current_venue_encore`, `song_old_venue="Play in the
  latest venue to continue your career"`, `song_quickplay="Play Career Mode
  to get more songs"`, `song_win_easy/other`, plus encore rows
  `encore_song_listing` / `encore_song_career_listing`.
- Side info in `sel_song.milo` (encrypted; likely picture slot + song/artist
  text — *unverified*): candidates are a `UIPicture` (`picture_venue` for
  venue art, band logo for bonus songs) — do not assert slot positions.

**Current Blood** (`draw_menu/list_start/update_menu game.blood:1181-1307,
892-942`): flat 8-row list (title / artist / venue per row, red selected
row, gold scrollbar), no header rows, no per-song stars/score/checkmark,
no locked state (all 40/24 always selectable), venue shown as right-aligned
text instead of a header, difficulty chips + PLAY invented in the left panel,
logo-or-generic at 100×100 + venue-status render (proxy, §1.2).

**Parity checklist:**
- [ ] Header rows between venue groups with `song_header_*` text, dark-red
  tint (list-type colour header = (0.7,0,0) all states).
- [ ] Row states from list-type colours: title normal near-black, focused
  blue (0,0,1), selecting red (1,0,0), disabled grey (0.5,0.5,0.5);
  gold stars white, grey stars grey, checkmark red, blurb dark — these are
  material tints over unknown Milo backgrounds, so use them as *relative*
  state colours on the port's dark panel.
- [ ] Per-row: star review (use `3_star/4_star/5_star` symbol strings from
  `scoring.dtb` until star meshes exist), best score, checkmark when beaten.
  (Port has no per-song best-score/star state yet — add minimal state arrays.)
- [ ] Locked rows: show the exact blurb strings above, greyed, unselectable
  (career progression: previous venue incomplete → `song_current_venue`,
  older venue → `song_old_venue`; quickplay locked bonus → `song_quickplay`).
- [ ] Keep 8-visible-rows + `list_start` scrolling (port already matches the
  pos+headers offset idea); add header rows into the scroll count.
- [ ] Side panel (proposal): picture slot 128×128 — bonus song logo
  (`us_logo_<song>`, generic fallback §1.3), career song → generic logo or
  `picture_venue` placeholder; **remove** venue-status render from this
  screen (wrong system) and the invented difficulty chips/PLAY (difficulty
  is a separate screen, §5).
- [ ] `setlist_top` art (encrypted) → typographic header band until decoded.

## 7. Loading screen

**Original** (`loading.dtb`): single panel `loading.milo`; on enter
`tip.lbl ← tips.random_tip` (localized), bank loader reset;
`animate_forever_30fps` on **`flyingtape2.grp`** and **`loading_word.grp`**
forever; screen then transitions to `game_screen`. Tips come from
`tips.dtb` groups: `loading_tip1..12` (general), `comedy_tip1..15`,
`easy_tip1..3` / `advanced_tip1..5` (by difficulty), `multi_coop_tip1..9`,
`encore_tip1..6`, `freebird_tip1..6`, plus per-song locale keys
`loading_tip_<songid>` for all 24 bonus songs (full text in JSON
`locale_relevant`; Blood's trimmed versions in `loading_tip_for` differ in
wording from locale for several songs — e.g. collide, elephantbones,
fallofpangea, ftk, newblack, onfortheroad, radiumeyes, rawdog,
thunderhorse, trogdor — prefer locale text verbatim).

**Current Blood** (`draw_loading game.blood:1996-2023`, phase 5): logo/poster
top, title/artist, pulsing gold “LOADING” (size 5) at 33 ms toggle, a
red-segment sweep labelled flying tape, `TIP` + wrapped tip
(`loading_tip_for`: career = general tips 1–8 cycled by `sid%8`, bonus =
trimmed per-song strings). No `loading_word` art, no 30 fps groups, tip pool
ignores comedy/easy/advanced/encore/freebird groups and tips 9–12.

**Parity checklist:**
- [ ] LOADING word: locale `LOADING = "LOADING...."` (4 dots) / meta
  `METALOADING = "LOADING"` — use the dotted form on the game loading screen.
- [ ] Two looping groups at 30 fps: word pulse/shimmer + flying tape sweep
  (port sweep exists; drive both from `anim_ms` at 33 ms steps, wrap forever).
- [ ] Tip pool by context: general 1–12 always; per-song `loading_tip_<id>`
  for bonus songs (exact locale text); difficulty-gated easy/advanced and
  comedy/encore/freebird groups when those modes exist. Replace trimmed
  strings with locale verbatim (watch text width — wrap at ~600 px as today).
- [ ] Song title/artist on loading is a port invention (no DTB label) —
  keep only if you also keep it out of claims; the DTB screen is word+tape+tip.

## 8. Gameplay HUD + track

Original stack (`game.dtb GAME_PANELS`, in order): `midi_loader_panel, game,
<TRACK_MASK>, world_panel, track_panel, hud, mtv_overlay_panel`, plus
`fade_panel` on transitions. HUD file by mode (`modes.dtb`): career/quickplay/
tutorial `hud_sp.milo`, practice `hud_practice.milo`, defaults/attract
`hud_blank.milo`, versus/faceoff `hud_vs.milo`, coop `hud_coop.milo`
(surfaces: practice/tutorial override `rosewood`).

### 8.1 Components (from `hud_objects.dtb` + `hud/gen/*.milo_ps2` names)

- **Crowd/rock meter** (`crowd_meter.milo`, `BandCrowdMeterDir`):
  `needle_anim` drives a needle; whole-meter colour states
  `red_anim / yellow_anim / green_anim` + `warning_anim` (below warning
  level), `value 0..1`. Thresholds from `scoring.dtb` crowd configs:
  `warning_level=0.15`, `lose_level=0.01` (all difficulties); ranges/free-ride
  differ per difficulty (JSON/`scoring.dtb`).
- **Star power meter** (`star_meter.milo`, `BandStarMeterDir`):
  `main_group` always animated, `ready_group` drawn+animated only when
  ready, `fill_group` only while filling, `engage_anim_1/2`.
  `scoring.star_power`: ready_level 0.5, deploy_rate 0.125/beat, star_phrase
  +0.25, multiplier ×2, min_length 2 beats.
- **Score display** (`score_display.milo`, `BandScoreDisplay`):
  per-digit `display_meshs` with `digit_mats` 0–9 + `blank_mat` (leading
  blanks hide, not zeros).
- **Streak display** (`streak_display.milo`, `BandStreakDisplay`):
  `color_anim` (MatAnim per streak state) tints frame/glow,
  `shake_anim` fired on new streak, `mult_glow_mesh` (hidden at no streak),
  `mult_frame_mat`, per-colour `led_mats/led_meshs`, `mult_digit_mesh` +
  `x_digit_mesh`, `blown_mesh_1/2` + `blown_mat` shown for
  `blown_display_time` (0–5 s) when a streak blows.
- **Lead meter** (`lead_meter.milo`, `BandLeadMeter`, multiplayer only):
  `pegged_anim_1/2`, `lens_mesh` with neutral/win/lose mats. Skip in 1P.
- **MTV overlay** (`mtv_overlay.milo`): `song_text`, `artist_text`,
  `song_caption`, `mtv_campaign_song_id.view`, shadow label pair;
  locale `mtv_made_famous = "as made famous by"` → caption form
  “\<title\> as made famous by \<artist\>” at song start.
- **Track** (`track.milo` via `track_panel.dtb`): `TRACK_END_FRAME=1920`,
  `nowbar_1..5` + `pop_smasher`/`set_smasher_glowing(TRUE)` on extend,
  `track_mask` panel. Receptors are the smasher mats
  (`gem_smasher`, `gem_smasher_<colour>`, `now_ring_<colour>`);
  hit bursts are views `smash_normal/smash_star/smash_bonus.view`,
  combo views `smash_combo[_lightning].view` (`combo2_angle=12°`),
  `burn {normal:0, whammy:10, bonus:20}`.
- **Gems/tails** (`track_graphics.dtb`): parts `kMeshGem, kMeshGemGlow,
  kMeshTop, kMeshGemMiss(=Gem), kMeshHopoTop(=Top), kMeshStar(=Gem),
  kMeshStarTop(=Top)`; mat formats `gem_%s, tail_%s, tail_glow_%s,
  gem_starpower_%s, dot_top_hopo2_%s`; fps 30; `tail_glow_width=1.5`,
  tight `0.7`, `sparkle_len=1.0`; slot colours green/red/yellow/blue/orange.
  Geometry: `track_width=20, horizon_y=110, remove_y=-15, alpha_dist=40,
  horizon_tail_clip=7, nowbar_tail_clip=1.5, near=50, far=200`;
  speeds Easy/Med 1.0, Hard/Expert 1.4.

### 8.2 Current Blood vs original

Blood is closest here (`draw_gameplay 1549-1723`, `draw_rock_meter
1420-1475`, `draw_score_hud 1477-1506`, `draw_feedback 1508-1547`,
`draw_gem/draw_note_tail 1776-1820`): segmented red/yellow/green rock bar +
needle + warning tick + blinking LOW ROCK!, star bar with 50% ready tick +
PRESS X pulse, right-aligned SCORE/STREAK/MULTIPLIER, +points/GOOD/PERFECT/
MISS/OVERSTRUM popup, chamfered gems (HOPO white top, star inlay), glow
tails, receptors with A S D F G letters, beat lines on a 250 ms eighth grid,
nowbar halo. **Gaps, concretely:**

- Rock meter: port thirds are fixed ⅓/⅓/⅓; original switches colour state
  by value with a distinct warning state below 0.15. Re-map zones to
  value (red < warning, yellow mid, green high) and keep the needle.
- Score panel invents a persistent song-progress bar + title/artist block;
  no HUD component with those names exists — title/artist evidence is the
  MTV overlay (start-of-song caption). Remove progress bar or mark as
  port-only; add MTV caption line with shadow at song start.
- Streak: port shows text number + multiplier number; original has
  colour-state frame anim, new-streak shake, LED indicators, “×N” digit+X
  meshes, and a blown-streak indicator. Add: shake on milestone streaks
  (10/20/30 = ×2/×3/×4 from `scoring.streaks`), blown flash timed
  (`blown_display_time` — pick ~1 s; exact value is per-Milo), LED pips.
- Score digits: leading-zero suppression is already visual (right-aligned
  number); blank-mat behaviour ≈ current. Low priority.
- Receptors: port ellipses + letters approximate `gem_smasher`/`now_ring`;
  add a ring pulse on hit using the smash/bonus view colours (P2 particle
  views are track.milo geometry — approximate with expanding rings, which
  port already does for flashes).
- Track surface texture (§1.6): tile the 128×256 outfit surface under the
  lanes (or tint the highway by outfit average colour as a cheap first step).
- Beat lines in port are a fixed 120 BPM grid
  (`BEAT_LINE_STEP_MS=250`); original beat events come from the chart tempo
  (`track_events` already drives `beat_phase` — keep, don't add visuals).

## 9. Pause / results / lose

### 9.1 Pause (`pause.dtb`, `pause.milo`)

Panel buttons: `resume.btn` (default focus), `restart.btn`,
`audio_options.btn`, `video_options.btn`, `quit.btn`, plus `reset.btn`
(lefty flip, with `lefty_restart` confirmation screen); handlers are
`PAUSE_SCREEN_HANDLERS` / `PAUSE_SELECT_START_HANDLER`; START resumes;
practice variant (`pract_pause.milo`) swaps in section/change-speed/newsong
buttons (career vs normal views). Sub-screens: pause audio/video settings
(same widgets as §10 options), controller-loss warning
(`pause_controller.milo`, `pause_controller_msg.lbl`).

**Current:** dim overlay + 3 text lines (ESC/ENTER resume, R restart,
Q quit) at `game.blood:1904-1911`. **Checklist:** render as a button list
(RESUME/RESTART/AUDIO/VIDEO/QUIT, locale `pause_resume/pause_restart/
pause_quit`, title `pausetitle="PAUSED"`) with BandButton focus treatment,
focused item scale 1.05; keep keyboard equivalents. (P1)

### 9.2 Results / endgame (`endgame.dtb`, `endgame.milo`)

Main panel labels (exact): `endgame_song_data.lbl` (song text),
`endgame_diff_data.lbl` (difficulty symbol), `endgame_score_data.lbl`
(`%d`-localized score), `endgame_streak_data.lbl` (`eg_streak_format =
"%i Note Streak!"`), `endgame_percent_data.lbl` (`eg_percent_format="%d%%"`),
`endgame_review_data.lbl` (star rating symbol), `percentbar_p1.mesh`
(scale.x = percent_hit/100), `endgame_headline.lbl` (generated, below),
buttons `me_continue.btn` (focus), `me_morestats.btn`.
More-stats screen (`endgame_stats.milo`): scrollable receipt list
(`receipt_scroll.tnm`, up/down stop scrolling) with per-player
`_notes_hit` (`gems_hit/gems_total`), `_sp_phrases`, `_streaks_broken`,
`stat_avg_multi_format="%d.%dx"`, headers `stat_header="Detailed Breakdown"`.
Between results and next play, career also passes (as applicable):
`cashaward_panel` (receipt: `ca_reason`, deductions `ca_blurb2..25` with
amounts, `ca_yourcut="YOU GET:"`), `status_screen`/`sponsorshipN` (§1.2,
`sponsor_title="YOU GOT SPONSORED!"`, blurb1–9 by status), `unlock_venue`
(`unlockvenue<status-1>.milo`, `unlock_anim.grp`), `unlock_guitar`,
`highscore` (name entry + `hs_stats`), `complete_panel`
(`comp_restart="Replay"`, `comp_selsong="New Song"`, `comp_quit="Exit"`),
`win_game` (difficulty letter `win_easy/medium/hard/expert`, fade to
black 1 s / white 1 s / in 4 s / input delay 6 s), and the **encore**
offer (`endgame_encore.milo`: score/review/money labels, letter2 from
`ENDGAME_ENCORE_LETTERS` or Free Bird text, yes/no buttons ×3 Free-Bird
stages animated 0.15 s each).

**Headline generation (replace Blood's short phrases):** templates
`headline1="{GH_ADJ} {GH_NOUN} from {GH_BAND} at {GH_VENUE}"`,
`headline2="{GH_BAND} {GH_VERB} {GH_VENUE} with {GH_ADJ} {GH_NOUN}"`,
`headline_perfect[_coop]`, battle/vs variants; banks ADJS/VERBS/VERBS_PAST/NOUNS by star tier
(5★→a-bank, 4★→b, ≤3★→c — via `index = num_stars-3` in
`HEADLINE_HANDLERS`), full word lists in `locale_relevant` (JSON) /
§JSON `endgame_headline_banks`. Deterministic choice is fine for the port.

**Current Blood** (`draw_results game.blood:1913-1994`): SONG COMPLETE/
FAILED, title/artist/venue, short headline (`results_headline`:
“Sensational performance!” etc. — **not** the newspaper headline),
difficulty, SCORE/MAX COMBO/NOTES HIT %, 5 drawn stars, 4★/5★ thresholds,
RETRY/SONG LIST buttons, side status+poster/logo (proxy art §1.2).
**Checklist (P0/P1):**
- [ ] Headline = generated template above (venue display name, band name
  slot — port has no band name; use venue/song as band slot or a fixed
  band name, but keep the template/bank structure).
- [ ] Add percent bar (scale = %hit) under percent label; use exact label
  formats: Score, “%i Note Streak!”, “%d%%”, review stars.
- [ ] Add MORE STATS button → scrollable receipt list with the three
  per-player rows + avg multiplier.
- [ ] (P1) Career-only interstitials cashaward → status/sponsorship →
  unlock-venue, in that order (`post_show_screen` handler), even if amounts
  are port-computed; encore offer via `encore_unlock_check` /
  `encore_newly_unlocked` (game.dtb/endgame.dtb) when the campaign unlocks it.
- [ ] Side art: endgame picture slot default is `photo_metal10` (§1.5) —
  once photos are packed, show selected outfit's photo (skin 0) here;
  until then keep status render but label it a proxy in code comments.

### 9.3 Lose (`lose.dtb`, `lose.milo`) — a *different* screen from results

Labels: `lose_song_data.lbl`, `lose_diff_data.lbl` (coop `%s/%s`),
`lose_progress_data.lbl` (`percent_complete_format="%d%% complete"`).
Two button views: career (`lose_restart_career, lose_practice_career,
lose_selsong_career, lose_quit_career`, focus restart-career) vs normal
(`lose_restart_normal, lose_selsong_normal, lose_quit_normal`); locale
`lose_title="SONG FAILED"`, `lose_restart="RETRY"`, `lose_practice=
"PRACTICE"`, `lose_selsong="NEW SONG"`, `lose_quit="EXIT"`, `lose_diff=
"DIFFICULTY:"`. Lose music slows over `LOSE_MUSIC_SLOW_SEC=2`.

**Current Blood** reuses `draw_results` with SONG FAILED (no percent-complete
label, no practice button). **Checklist (P1):** separate lose screen with
the 4 labels + career/normal button sets above; RETRY (normal) / CONTINUE
career semantics per DTB (`continue_screen`).

## 10. Options (for completeness; no Blood screen today)

`options.dtb`: `options.milo` buttons op_audio/op_video/op_data/
memory_card/op_bonus(op credits); audio (`game_settings.milo`,
`SLIDER_LEVELS=12`): sliders `gs_band/gs_guitar/gs_sfx.sld` (12 steps) +
`stereo.chk`; video (`video_settings.milo`): `gs_left_p1/p2.btn`,
`lefty1/2.chk`, `p_scan.chk` (+ pscan warning/switching screens),
`widescreen.chk`, lag calibration (`lag.milo`: countdown, instructions,
autocalibrate/reset buttons). Blood has `OptionsState` (volumes, stereo,
lefty, sync offset) but **no options UI**. P2: text/button replica with
12-step sliders; lag/pscan can remain stubs.

Store (`career.dtb store_panel`, `store.milo`): category buttons
guitars/skins/songs/characters/outfits/videos, poster/logo/cash/cost
widgets (§1.3–1.4), sold tag. No Blood equivalent. P2/out-of-scope unless
career economy is implemented. Same for credits (`list_credits.milo`
elements title/center/name/centername), band/profile management screens
(`manage_band.milo`, `nameprof.milo`, 8 slots) and multiplayer
(compete/coop panels, `winner_photo*.mesh` — photo_* usage candidate).

## 11. Prioritized implementation plan

**P0 — cheap, high parity-per-effort (do first):**
1. Helpbar renderer (bottom bar, per-screen bindings §3) replacing invented
   footers in menu/pause/lose/results.
2. Fix asset selection bugs: stop deriving status render from venue.
   Until character/outfit state exists, use the song's quickplay outfit
   (JSON `songs[].quickplay.character_outfit`, default `punk1` from
   `main.dtb reset_player_settings`) → `status_<outfit>`; delete or
   rename `status_sprite_for_venue` (keep the function only as a labelled
   fallback for the menu side slot, with a comment citing `status_panel`).
3. Full splash legal (3 lines) + exact `PRESS ANY BUTTON TO BEGIN`.
4. Results headline generator from locale banks (templates §9.2) replacing
   `results_headline` phrases; add percent bar + exact `eg_*` formats.
5. Loading tips: locale-verbatim per-song strings; add tips 9–12 and
   difficulty/comedy groups to the pool; dotted `LOADING....`.
6. MTV overlay caption “\<title\> as made famous by \<artist\>” (shadow +
   face labels) fading at song start; remove invented persistent
   progress/title block from the score panel (or gate it as port-only).
7. Rock-meter zones by value (warning 0.15) instead of fixed thirds;
   streak shake + blown-streak flash + ×N drawn as digit+X.

**P1 — screen-structure parity:**
8. Split phase 1 into original screens: main menu (§5) → career hub →
   venue select → song list → difficulty (career order) / quickplay order
   (song → difficulty). Reuse current list rendering inside the song-list
   screen only.
9. Song-list headers, stars/score/checkmark/blurb rows, locked blurbs (§6)
   + minimal per-song state (best score, stars, beaten) in `gh.Game`.
10. Pause as button list (§9.1); separate lose screen (§9.3).
11. Pack photos (76×128×128 RGBA = 76×65536 B ≈ 4.9 MB in ui.bin — add as a
    *trailing* section like status/posters so old ui.bin still loads, cf.
    `load_ui` length guards) and use `photo_<outfit><skin0>` in character/
    endgame picture slots.
12. More-stats receipt screen (§9.2); career interstitials
    cashaward/status in simplified form.

**P2 — after a Milo decoder exists (true pixel parity):**
13. Decode `.milo_ps2` (splash/main/sel_song/loading/endgame/HUD/track) and
    replace every §8 proposal coordinate with extracted mesh transforms;
    then `loading_word/newspaper_logo/setlist_top/soldtag/you_rock` become
    real art instead of typographic recreations.
14. Track surface tiling by outfit (§1.6); smasher/combo particle views;
    store/credits/profile/multiplayer screens; options incl. lag/pscan.

## 12. Screen-by-screen checklist (copy to task list)

| Screen | Must show (original names) | Assets | Animation | Blood today |
|---|---|---|---|---|
| Splash | splash.view, splash_legal.view, PRESS ANY BUTTON TO BEGIN | splash logo mesh (encrypted) | 3.333 s loop; attract @60 s | Layered text + truncated legal — fix legal/string |
| Main | main_career/quickspin/multiplayer/tutorial/options .btn | main.milo art | focus scale 1.05 | **Missing** — add buttons |
| Career hub | cm_letsrock/hero/guitar/store, cm_char/guitar/cash/band/score/career .lbl | character 3D (port: photo/status) | — | Missing |
| Difficulty | sd_diff1-4.btn, sd_*_status.lbl | sel_difficulty.milo | focus | Chips in menu — move to own screen |
| Venue | sv_<venue>.btn ×8, venue_anims.grp | venue map frames 1–8 | 0.3 s scroll | Text only — add screen |
| Song list | ss_song.lst: header/title/stars/gold/score/check/blurb | list_song(2).milo, setlist_top, logos | scroll repeat 80 ms, preview | Flat 8 rows — add headers/stars/locked |
| Loading | loading_word.grp, flyingtape2.grp, tip.lbl | loading_word art | 30 fps forever ×2 | Pulse + sweep + tip — fix tips/text |
| HUD | crowd needle+3 anims, star main/ready/fill, score digits, streak color/shake/LED/X/blown, mtv caption | hud_*.milo, you_rock | meter slide-in (480f) | Close — fix zones/streak/mtv (§8.2) |
| Track | nowbar_1-5, smasher mats, gem/tail mats, surface texture | track.milo, surfaces/<outfit> | track anim 1920f | Flat highway — add surface (§1.6) |
| Pause | resume/restart/audio/video/quit .btn | pause.milo | focus | Text lines — make buttons |
| Results | headline, score/streak/percent/review, percentbar, continue/morestats | newspaper_logo, picture_endgame (photo_metal10 def.) | win msg 3 s | Close — fix headline/bar/stats |
| Lose | song/diff/progress .lbl, career+normal buttons | lose.milo | music slow 2 s | Reused results — split screen |
| Options | sliders ×3 (12 steps), stereo/lefty/pscan/widescreen .chk | game_settings/video_settings.milo | — | State only, no UI |

Fonts for all of the above: Helvetica-black/condensed family via existing
atlas (§3); headlines at size_idx 4–5, headers 2–3, body 1–2, fine print 0.
Focus language everywhere: focused button scale ×1.05 + green tint,
selecting white/red flash, disabled grey (BandButton defaults).
