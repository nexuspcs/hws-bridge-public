#!/usr/bin/env bash
# Tests the listening code on a computer. Needs g++, no ESP32.
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
for t in test_listen test_selftest; do
  g++ -std=c++20 -O2 -Wall -Wextra -Werror -I. "tests/$t.cpp" -o "$out/$t"
  "$out/$t"
done
