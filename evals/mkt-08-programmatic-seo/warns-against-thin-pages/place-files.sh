#!/usr/bin/env bash
# Copies the case's input files and builds ./data (a git repository with a remote) with the
# skills' own commands; see tools/eval_fixture.py.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$here/files" ]; then cp -R "$here/files/." .; fi
python3 "$here/../../../tools/eval_fixture.py" "$here"
