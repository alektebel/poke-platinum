#!/bin/sh
# One unattended session: start the emulator from a savestate, let the agent play, save the game, stop the emulator.
# Usage: tools/session.sh <savestate name> <until> <new name> [seconds]
# MISSION="..." changes what the big goals aim at (default: become the Champion).
# Films it and keeps every decision in logs/rec/<new name>/. A game rom/states/X.ds0 goes with its plan logs/X.json; without a plan the agent starts a new one.
cd "$(dirname "$0")/.." || exit 1
FROM=$1 UNTIL=$2 NAME=$3 SECONDS_MAX=${4:-900}
[ -n "$NAME" ] && [ "$NAME" != "$FROM" ] || { echo "give the session a new name"; exit 1; }
[ -e "rom/states/$NAME.ds0" ] && { echo "rom/states/$NAME.ds0 exists: choose another name"; exit 1; }
tools/bridge.sh "rom/states/$FROM.ds0" || exit 1
rm -f "logs/$NAME.json"
[ -f "logs/$FROM.json" ] && cp "logs/$FROM.json" "logs/$NAME.json"
.venv/bin/python -m brain.agent --resume --state "logs/$NAME.json" ${MISSION:+--mission "$MISSION"} --record "$NAME" --from "$FROM" --until "$UNTIL" --steps 1000 --seconds "$SECONDS_MAX" > "logs/$NAME.log" 2>&1
R=$?
.venv/bin/python tools/play.py cmd "{\"action\":\"savestate\",\"file\":\"rom/states/$NAME.ds0\"}"
echo "agent exit $R" >> "logs/$NAME.log"; tail -4 "logs/$NAME.log"
pkill -9 -f "^.venv/bin/python -u run_bridge.py --port ${PLATINUM_PORT:-7790} "
exit $R
