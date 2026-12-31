#!/bin/sh
# (Re)start the bridge on a virtual display, so no window opens. Usage: tools/bridge.sh [savestate]
# PLATINUM_PORT=7791 runs a second one beside it (default 7790).
cd "$(dirname "$0")/.." || exit 1
mkdir -p logs
PORT=${PLATINUM_PORT:-7790} LOG=logs/bridge-${PLATINUM_PORT:-7790}.log
STATE=${1:-rom/states/bedroom.ds0}
[ -f "$STATE" ] || { echo "no such savestate: $STATE"; exit 1; }
start() {
  pkill -9 -f "^.venv/bin/python -u run_bridge.py --port $PORT " && sleep 1
  rm -f "$LOG"; touch "$LOG"
  setsid nohup xvfb-run -a -s "-screen 0 640x800x24" .venv/bin/python -u run_bridge.py --port "$PORT" --load-state "$STATE" > "$LOG" 2>&1 &
  i=0
  until grep -q "savestate loaded" "$LOG"; do
    i=$((i+1)); [ $i -gt 120 ] && return 1
    grep -q "load failed\|Traceback\|Segmentation" "$LOG" && return 1
    sleep 0.5
  done
  sleep 2
  curl -sf -m 5 "localhost:$PORT/view" > /dev/null      # still alive after drawing the loaded game
}
# DeSmuME crashes now and then while loading a game, so try again
start || start || start || { echo "the bridge did not start:"; tail -5 "$LOG"; exit 1; }
echo "bridge ready: http://127.0.0.1:$PORT/"
