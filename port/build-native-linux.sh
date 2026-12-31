#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH"
blood build gh2 --target linux-x64 --emit staticlib -o native/libgh2.a
clang -O2 $(pkg-config --cflags sdl2) -o gh2-native \
  native/main.c native/host.c native/stb_vorbis.c native/libgh2.a \
  $(pkg-config --libs sdl2) -lm -lpthread -ldl
echo "Built $(pwd)/gh2-native"
