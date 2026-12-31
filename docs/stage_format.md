# Live stage data and director

How the port stages gameplay: one venue world, seen by the original cameras.
Data: `port/src/stage_meta.blood`, generated from the disc by
`tools/build_stage.py`. Code: `port/src/stage_world.blood`.

## CamShot

Each venue's `.milo_ps2` holds its CamShots. A shot is a list of key frames plus
properties the director reads (category, distance, facing, solo, star power).

Key frame (`FRAMES`, 19 floats): hold, blend, ease, vertical fov, eye (3), forward
(3), up (3), screen offset (2), shake (4: chance per frame, amplitude, max pitch,
max roll in degrees). Times are frames at 30 fps, or 480 to a beat in shots with
`FLAG_BEATS`. No shot loops: one that has run out holds its last frame.

- `FRAME_PARENT`: the eye is relative to this bone's position (never its rotation).
- `TARGETS`: bones to aim at; the aim point is their mean. An empty bone name means
  the character's root.
- Codes are `owner * 16 + bone`; owners 1 guitarist, 2 singer, 3 bassist, 4 drummer;
  bones 0 root, 1-3 spine, 4 neck, 5 head, 6-8 frets 20, 9 and 1.

Evaluation, from the decompiled code:

| Function | Does |
|---|---|
| `FUN_002633e0` | Picks two key frames and the blend. A shot with no duration stays on frame 0; many carry an unused default frame behind it. |
| `FUN_002d9318` | Ease: `atan(s(2t-1)) / (2 atan s) + 0.5` |
| `FUN_00266570` | Blends poses, aims at the target, then slides the eye so the target lands at the screen offset (NDC, y up) |
| `FUN_00266fd8` | Aim smoothing: moves 0.9 x the screen distance to where the target should be |
| `FUN_00262f08` | Shake: random kicks move a goal, a spring (0.02, damping 0.9) follows |

After the frames a shot lists the crowd members shown as full 3D figures
(`NEAR_MEMBERS`), the meshes and band members it hides, and the one crowd set it
draws (`SHOT_CROWD`).

## Director (`world_objects_worldbase.dtb`)

- An INTRO shot for six bars. After that each downbeat counts down; at zero a new
  shot runs for a random number of bars from `CAMERA_DURATIONS[venue][excitement]`.
- A new shot never faces the same way as the last one. After a far shot, a near one.
- Solos, star power and low excitement each need shots flagged for them.
- WIN 1.75 s after the last note, LOSE at once on failing.

## Song clock and cues

`BEAT_DELTA` holds each beat's length in ms (bit 15: downbeat) from the song's own
tempo map. `EVENT_CODE` holds the text events of the MIDI (band play and idle, solos,
lighters, lighting). The codes are listed in `apply_event` in `stage_world.blood`.

## Lighting

`tools/stage_lights.py` decodes each venue's LightPresets into `light_meta.blood`;
`lighting.blood` steps them on the song's lighting events (codes 70, 71 and 72) and blends
between them. The rules below were matched against PS2 footage of the battle venue.

- Prelit material: `texture x (vertex colour x ambient + lights)`.
- Not prelit: `texture x material colour x (ambient + lights)`; the vertex colours are leftovers.
- A light's strength is `reach / (reach + distance)`: half at its range.

### Lamps, fire and sparks

`world/<venue>/og/gen/<venue>_lighting.milo_ps2` holds the lamps. `tools/lamp_scene.py` decodes it
into `lamp_meta.blood`, and `lamps.blood` draws it over the stage.

- `Spotlight` (rev 20): world transform (12 f32 at byte 90), beam list (length, far and near radius,
  material, offset, pitch, yaw), can group, target, then flare, lens and floor-circle materials.
- `LightPreset` keyframes give each spotlight an intensity, quaternion, RGB and target. Lamps follow
  the same keyframe and fade as the venue lighting.
- Cans stand with their +Y towards the target. Targets that name a band member use the quaternion or
  the rest axis instead.
- `EventTrigger`s start the effects: `peak_on_FIRE_AMP` shows `fire_particles_on.grp`,
  `excitement_great` runs the outlet sparks. Here fire shows at peak excitement or star power, sparks
  at great or star power, in bursts keyed by the emit-rate animation.

Matched by eye, not authored: the beam, floor circle and flare brightness (`lamps.blood` constants),
the beam's flat cone shape and the flare's facing falloff.

### Screens, neon and moving props

`tools/venue_anim.py` follows each venue's `EventTrigger`s (`intro_start`, `start`,
`excitement_bad/okay/great`) through `AnimFilter`s and `Group`s to the `MatAnim`s and `TransAnim`s
they play, and writes `anim_meta.blood`. `venue_anim.blood` draws a bound mesh with the texture,
material colour, UV scale and offset, and pose of the current frame. This covers the battle venue's
scoreboard screen and tickers, the festival's torch flames and most venues' props.

- An `AnimFilter` maps time to a frame as `scale * t + offset`; type 1 loops `start..end`, type 0
  clamps. Frames are taken as 30 a second. This reading of the filter fields is inferred.
- Excitement 0 and 1 are "bad", 2 "okay", 3 and up (or star power) "great".
- Additive stage materials with blend 4 keep their authored alpha (source-alpha add); blend 2 ignores it.
- Dynamic beams whose material or animation dims them are drawn as authored. Beams left at full
  alpha are still capped (55, stone 35: chosen by eye), and large ones fade with screen coverage.

Not ported: `ParticleSysAnim`, `MeshAnim`, `EnvAnim`, `LightAnim`, UV rotation, trigger delays,
animations fired by hits, encore and win effects. No animation in the data targets the hanging lamps'
swing or the cop lights. `world/shared/fest_1.ipu` is a placeholder video that no scene names.

## Known differences

- The guitarist stands on the start mark; walking between waypoints is not ported,
  so shots that need another waypoint (`FLAG_BAD_START`) are left out.
- `intro_encore1` in the theatre rides on an animated prop and is skipped.
- Venue cameras keep their vertical field of view at 16:9.

## Who is on stage

- The guitarist wears the picked outfit in career and two-player songs, else
  the song's `quickplay character_outfit` (`gh.band.wanted_outfit`).
- Two players (`world_objects.dtb` `set_multiplayer`): both guitarists on
  `start_guitarist0mp`/`1mp` (`MP_MARKS`), no singer or bassist. Player 2 on
  the bass part holds a bass.
- Each venue has its drum kit `dw_<venue>_drums` (matched by name).
- Crowd pictures are 108x144, or 216x288 for models near the camera, and
  filtered when enlarged.

## Before the song

- `begin_intro` picks a venue `intro_*` shot and counts down its length;
  `song_time_ms` stays 0 while `intro_left_ms` runs, and `gh.update` returns the
  time as a negative number. Hosts start the music when it reaches 0.
- The track rolls out 2 s before the song (`TRACK_EXTEND_MS`): the camera travels
  back 127.2 units in 750 ms, the smashers pop from 1.3 s, the meters slide in at
  1.8 s. The caption shows from 1 to 6 s after the intro begins.
- A restart skips the shot and keeps the 2 s roll-out.

## Sky and visibility

- The screen is cleared to black. Stonehenge has its own sky meshes; the
  festival's sky is `dome_sky.mesh` in `fest.milo_ps2`, which follows the
  camera. `build_stage.py` writes it as coloured vertices (`SKY_*`).
- Venue meshes show or hide by their `showing` byte and the EventTriggers for
  crowd excitement and star power (flag bits 9..12 in `mesh_art`). Bit 13 is
  the material's alpha test (small1's chain-link fence).
- One-shot animations wait at their first frame. Flames and smoke that end
  where they began run all the time.
- `BAND` in `songs_meta.blood` says who is on stage for a song.
