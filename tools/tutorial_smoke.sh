#!/bin/sh
# Native scripted-lesson smoke (goal2-tutorialplus).
#
# Drives the native macOS binary with GH2_SCRIPT frame schedules:
#   1. tuning lesson (flat 0): menu -> training -> lesson, ENTER-skip
#      the intro VO, play each fret x3 in the trainer, ENTER through
#      DONE/PANEL into the next lesson; assert tut_done bit 0 and
#      tut_flat=1 in the GH2_DEBUG log.
#   2. hammer-on trainer (flat 11, GH2_UNLOCK_ALL=1 for the group
#      gate): three green-strum/red/yellow sequences; assert
#      tut_done bit 11 and tut_flat=12 (hopo-real lesson) afterwards.
# GH2_SHOT_FRAME terminates the run at a fixed frame. Prints PASS/FAIL
# per scenario; exit 0 only if both pass.
#
# Prerequisites: port/gh2-native built via ./build-native-macos.sh and
# generated assets available under port/assets + port/web/data
# (tools/build_assets.sh, or symlinks to a built tree). Run from the
# repo root: sh tools/tutorial_smoke.sh
set -u
cd "$(dirname "$0")/.." || exit 1
BIN=port/gh2-native
if [ ! -x "$BIN" ]; then echo "tutorial_smoke: $BIN missing (run port/build-native-macos.sh)"; exit 1; fi
if [ ! -f port/assets/ui.bin ] || [ ! -f port/web/data/charts.bin ]; then
  echo "tutorial_smoke: generated assets missing under port/assets or port/web/data"
  exit 1
fi
TMPD=$(mktemp -d)
trap 'rm -rf "$TMPD"' EXIT
export SDL_AUDIODRIVER=dummy SDL_VIDEODRIVER=dummy GH2_DEBUG=1
export GH2_SHOT="$TMPD/shot.bmp"

run_case() {
  name=$1; shot=$2; unlock=$3; script=$4; log=$5; shift 5
  echo "== $name"
  # Fresh save per case so tut_done masks are exact.
  export GH2_SAVE="$TMPD/$name-save.bin"
  if [ -n "$unlock" ]; then
    (cd port && GH2_SCRIPT="$script" GH2_SHOT_FRAME="$shot" GH2_UNLOCK_ALL=1 \
       ./gh2-native >"$log" 2>&1)
  else
    (cd port && GH2_SCRIPT="$script" GH2_SHOT_FRAME="$shot" \
       ./gh2-native >"$log" 2>&1)
  fi
  for pat in "$@"; do
    if grep -q "$pat" "$log"; then
      echo "  ok: $pat"
    else
      echo "  FAIL: missing '$pat' in $name log"
      tail -5 "$log"
      return 1
    fi
  done
}

fail=0

# --- tuning ---------------------------------------------------------------
# 10 RETURN title->main (focus QUICK PLAY), DOWN DOWN -> TRAINING,
# RETURN groups/lesson list? (RETURN), RETURN detail, RETURN start.
# Intro: 6 VO lines skipped by RETURNs. Trainer: A/S/D/F/G + SPACE x3.
# RETURN x2: DONE skip -> PANEL -> continue to flat 1.
TUNE=""
add() { if [ -n "$TUNE" ]; then TUNE="$TUNE,$1"; else TUNE="$1"; fi; }
add "10:RETURN"; add "20:DOWN"; add "30:DOWN"; add "40:RETURN"
add "55:RETURN"; add "70:RETURN"; add "85:RETURN"
f=140; i=0
while [ $i -lt 7 ]; do add "$f:RETURN"; f=$((f + 40)); i=$((i + 1)); done
f=520; i=0
for lane in A S D F G A S D F G A S D F G; do
  add "$f:$lane+SPACE"; f=$((f + 30)); i=$((i + 1))
done
add "1080:RETURN"; add "1140:RETURN"
run_case "tuning" 1500 "" "$TUNE" "$TMPD/tuning.log" \
  "tut_done=1 " "tut_flat=1 " || fail=1

# --- hammer-on trainer ------------------------------------------------------
HOPO=""
addh() { if [ -n "$HOPO" ]; then HOPO="$HOPO,$1"; else HOPO="$1"; fi; }
addh "10:RETURN"; addh "20:DOWN"; addh "30:DOWN"; addh "40:RETURN"
addh "55:DOWN"; addh "65:DOWN"; addh "75:RETURN"
addh "90:DOWN"; addh "100:RETURN"; addh "115:RETURN"
f=170; i=0
while [ $i -lt 6 ]; do addh "$f:RETURN"; f=$((f + 40)); i=$((i + 1)); done
f=500; i=0
while [ $i -lt 3 ]; do
  addh "$f:A+SPACE"; addh "$((f + 12)):S"; addh "$((f + 24)):D"
  f=$((f + 48)); i=$((i + 1))
done
addh "760:RETURN"; addh "820:RETURN"
run_case "hopo" 1100 "1" "$HOPO" "$TMPD/hopo.log" \
  "tut_done=2048 " "tut_flat=12 " || fail=1

if [ $fail -ne 0 ]; then echo "tutorial_smoke: FAIL"; exit 1; fi
echo "tutorial_smoke: PASS"
