#!/bin/sh
# A run of days without a terminal and without anybody watching. It plays a frozen copy of the code (.bench/), so edits made meanwhile change nothing.
#   tools/alone.sh start juan0      a new run from rom/states/juan0.ds0
#   tools/alone.sh start            goes on with the last run, with the code as it is now
#   tools/alone.sh stop             saves and stops, Juan too
#   tools/alone.sh status           how far it is
# It starts again by itself after a crash, but not after the computer was off: then use "start" without a name.
# FAST_MODEL (juan-14b), BIG_MODEL (claude:opus) and LIGHT_MODEL (claude:sonnet) are who plays. There is no second planner: a benchmark
# measures one team, so without an answer from Claude the game waits. Keys are not passed on, so Jev cannot play here: use tools.stream.
cd "$(dirname "$0")/.." || exit 1
UNIT=platinum
case $1 in
  start)
    systemctl --user is-active -q $UNIT && { echo "it is running already: tools/alone.sh status"; exit 1; }
    pgrep -f "run_bridge.py --port ${PLATINUM_PORT:-7790} " > /dev/null && { echo "an emulator is running already on port ${PLATINUM_PORT:-7790}"; exit 1; }
    [ -z "$2" ] || .venv/bin/python -c 'import sys; from tools.stream import begin; begin(sys.argv[1])' "$2" || exit 1
    [ -f logs/stream.json ] || { echo "no run to go on with: name a save"; exit 1; }
    tools/freeze.sh || exit 1
    systemctl --user reset-failed $UNIT 2> /dev/null
    systemd-run --user -q --unit=$UNIT --collect --working-directory="$PWD/.bench" -p Restart=on-failure -p RestartSec=30 -p KillMode=mixed -p KillSignal=SIGINT \
      -p TimeoutStopSec=120 -p StandardOutput=append:"$PWD/logs/alone.log" -p StandardError=append:"$PWD/logs/alone.log" \
      --setenv=FAST_MODEL="${FAST_MODEL:-juan-14b}" --setenv=BIG_MODEL="${BIG_MODEL:-claude:opus}" --setenv=LIGHT_MODEL="${LIGHT_MODEL:-claude:sonnet}" \
      --setenv=PACE_FPS="${PACE_FPS:-60}" --setenv=UNTIL="${UNTIL:-champion}" --setenv=SESSION_SECONDS="${SESSION_SECONDS:-1800}" \
      .venv/bin/python -u -m tools.stream || exit 1
    echo "running. The picture for OBS: http://127.0.0.1:7795/?stream   How far: tools/alone.sh status   Stop: tools/alone.sh stop" ;;
  stop)
    systemctl --user stop $UNIT && tail -2 logs/alone.log ;;
  status)
    echo "$UNIT: $(systemctl --user is-active $UNIT)"
    .venv/bin/python - <<'EOF'
import json
from tools.play import get
from tools.stream import RUN, more, read
r = read(RUN)
now = r.get("playing")
t = more(r.get("total"), read(f"logs/{now}.json").get("run"))
print(f"last save {r['saves'][-1]}" + (f", playing {now}" if now else "") if r else "no run yet")
if t:
    print(f"{t['timesteps']:,} timesteps, {t['choices']:,} choices by {' and '.join(t['players']) or 'nobody yet'}, ${t['usd']:.2f} at list price")
try:
    v = json.loads(get("/view"))
    print(f"{(v['trainer'] or {}).get('badges', 0)} of 8 badges, {(v['pokedex'] or {}).get('caught', 0)} caught, " + ", ".join(f"{m['species']} L{m['level']}" for m in v["party"]))
except Exception:
    print("no emulator is running")
EOF
    tail -3 logs/alone.log 2> /dev/null
    RUN=$(.venv/bin/python -c 'from tools.stream import RUN, read; print(read(RUN).get("name") or "")')
    [ -z "$RUN" ] || { echo; .venv/bin/python -m brain.landmarks "$RUN" | tail -12; } ;;
  *) sed -n 2,9p "$0"; exit 1 ;;
esac
