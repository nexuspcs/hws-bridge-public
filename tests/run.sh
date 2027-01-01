#!/usr/bin/env bash
# Tests the listening code on a computer. Needs g++ or clang++, no ESP32.
#
#   tests/run.sh
#   CXX=clang++ tests/run.sh
#   CXXFLAGS="-g -fsanitize=address,undefined -fno-sanitize-recover=all" tests/run.sh
set -euo pipefail
cd "$(dirname "$0")/.."
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
read -ra extra <<< "${CXXFLAGS:-}"
for test in test_listen test_selftest; do
  "${CXX:-g++}" -std=c++20 -O2 -Wall -Wextra "${extra[@]}" -Ifirmware "tests/$test.cpp" -o "$out/$test"
  "$out/$test"
done
