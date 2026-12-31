#!/bin/sh
# Build native/capture.c against the current Blood core and run it from port/.
# Usage: tools/capture.sh [--no-build] <gh2-capture args>; PPMs are converted to PNG.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export PATH="$HOME/.blood/bin:$PATH"
cd "$ROOT/port"
if [ "${1:-}" = "--no-build" ]; then shift; else
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) T=macos-arm64 ;; Darwin-*) T=macos-x64 ;; *) T=linux-x64 ;;
  esac
  blood build gh2 --target "$T" --emit staticlib -o native/libgh2.a
  clang -O2 -o gh2-capture native/capture.c native/libgh2.a -lm -lpthread
fi
# Each frame is converted right after its own process exits, so parallel runs can share -o.
./gh2-capture "$@" | python3 -c '
import sys, os
from PIL import Image
for p in sys.stdin.read().splitlines():
    if p: Image.open(p).save(p[:-3] + "png"); os.remove(p)
'
