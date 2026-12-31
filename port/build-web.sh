#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:$PATH"
blood build --target wasm32-unknown --emit cdylib -o web/gh2.wasm gh2
cp assets/ui.bin web/data/ui.bin
cp assets/charts.bin web/data/charts.bin
cp assets/band.bin web/data/band.bin
cp assets/multi_charts.bin web/data/multi_charts.bin
echo "Built web/gh2.wasm. Serve with: python3 -m http.server 8090 --directory $(pwd)/web"
