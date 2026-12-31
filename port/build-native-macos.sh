#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH"
# Prerequisites: Xcode Command Line Tools, Blood (https://blood-lang.org), SDL2 + pkg-config (brew install sdl2 pkg-config)
ARCH="$(uname -m)"
CFLAGS="$(pkg-config --cflags sdl2)"
LIBS="$(pkg-config --libs sdl2)"
if [ "$ARCH" = "arm64" ]; then
  blood build gh2 --target macos-arm64 --emit staticlib -o native/libgh2.a
  clang -O2 $CFLAGS -o gh2-native \
    native/main.c native/host.c native/stb_vorbis.c native/libgh2.a \
    $LIBS -lm -lpthread
else
  blood build gh2 --target macos-x64 --emit cdylib -o native/libgh2.dylib
  clang -O2 $CFLAGS -o gh2-native \
    native/main.c native/host.c native/stb_vorbis.c \
    -Lnative -lgh2 $LIBS -lm -lpthread -Wl,-rpath,@loader_path/native
fi
echo "Built $(pwd)/gh2-native (run from this folder so it finds assets/ and web/data/audio/)"
