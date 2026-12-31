#!/bin/sh
# Standard port verification: Blood check/tests, web/native builds, and optional smoke output.
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
ROOT=$(pwd)
export TMPDIR="$ROOT/tmp"
mkdir -p "$TMPDIR"
cd port
blood check
blood test
./build-web.sh
if [ "$(uname -s)" = "Darwin" ]; then
  ./build-native-macos.sh
else
  ./build-native-linux.sh
fi
echo "verify_port: OK (check + test + web + native)"
