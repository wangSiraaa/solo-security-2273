#!/bin/sh
# geometry round-trip self-test, the full acceptance drill, then the wall-plaque
# drill (which itself creates a detached worktree of the old version and folds
# read it there)
set -e
cd "$(dirname "$0")"
python3 tests/roundtrip.py
python3 demo/run_demo.py
python3 demo/run_wall_drill.py
