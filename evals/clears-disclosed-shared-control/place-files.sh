#!/usr/bin/env bash
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
build="$(mktemp -d)"
python3 "$here/../../tests/make_cases.py" "$build" >/dev/null
cp -R "$build/biomed_paper_clean/." .
rm -rf "$build"
