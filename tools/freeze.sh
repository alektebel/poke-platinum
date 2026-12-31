#!/bin/sh
# Copy the code to .bench/ so a queued benchmark is not changed by edits made meanwhile. Saves, logs and ROM stay shared.
# Then: cd .bench && BIG_MODEL=... LIGHT_MODEL=... tools/session.sh <savestate name> <until> <new name> [seconds]
cd "$(dirname "$0")/.." || exit 1
mkdir -p .bench
rsync -a --delete --exclude __pycache__ --exclude '/rom' --exclude '/logs' --exclude '/.venv' brain bridge tools run_bridge.py .bench/ || exit 1
for x in rom logs .venv; do [ -e ".bench/$x" ] || ln -s "../$x" ".bench/$x"; done
echo "frozen in .bench: $(find .bench/brain .bench/bridge .bench/tools -name '*.py' | LC_ALL=C sort | xargs cat | sha1sum | cut -c1-10)"
