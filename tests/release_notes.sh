#!/usr/bin/env bash
# What goes on the release page: that version's part of CHANGELOG.md, and how to put the file on a board.
#
#   tests/release_notes.sh 0.1.0
set -euo pipefail
cd "$(dirname "$0")/.."
version=$1
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "A version looks like 0.2.0, not $version" >&2; exit 1; }
repo=https://github.com/${GITHUB_REPOSITORY:-nexuspcs/hws-bridge-public}
notes=$(awk -v v="$version," '$1 == "##" { on = ($2 == v); next } on && (NF || seen) { seen = 1; print }' CHANGELOG.md)
[[ $notes ]] || { echo "CHANGELOG.md says nothing about $version" >&2; exit 1; }
cat <<END
$notes

### Put it on a board

1. Download \`hws-bridge-$version-esp32c3.factory.bin\`.
2. Plug a small ESP32-C3 board into your computer. Nothing else may be connected to it.
3. Open [web.esphome.io](https://web.esphome.io) in Chrome or Edge. Press Connect, then Install, and choose the file.
4. Give it your Wi-Fi when it asks. It needs a 2.4 GHz network. If it doesn't ask, press the three dots, then Configure Wi-Fi.

Then wire it up: [docs/build.md]($repo/blob/v$version/docs/build.md). It only listens. There's no password in the file and none on the board's page, so anybody on your Wi-Fi can read the temperatures. \`SHA256SUMS.txt\` is for checking the download.
END
