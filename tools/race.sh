#!/bin/sh
# Race of planning models over one stretch of the game: same save, same code, Jev makes the choices in all of them.
# Usage: tools/race.sh <race name> <savestate name> <until> <rounds> <seconds per session> [team ...]
# No fallback models here, so a result belongs to one team. Sessions that already exist are skipped, so it can be started again.
# A Nuzlocke race: NUZLOCKE=1 GAME_MINUTES=60 USD=3 tools/race.sh nuz1 nuzstart - 3 7200 claude qwen codex mistral
# A race of players with the same planners (Claude): tools/race.sh duel1 plat4 "map:Oreburgh City" 3 2400 jev juan random   (tools/juan.sh first)
# Results: python -m tools.benchmark, and python -m tools.timesteps <race name>
cd "$(dirname "$0")/.." || exit 1
RACE=$1 FROM=$2 UNTIL=$3 ROUNDS=$4 LIMIT=$5
[ -n "$LIMIT" ] || { sed -n 2,8p "$0"; exit 1; }
shift 5
[ $# -gt 0 ] || set -- claude qwen codex
[ -e "logs/$FROM.json" ] && echo "note: $FROM has a plan already, written by another model: all teams start from it"
round=1
while [ "$round" -le "$ROUNDS" ]; do
  for team in "$@"; do
    FAST_MODEL=jev
    case $team in
      jev|juan|juan-14b|random) BIG_MODEL=claude:opus LIGHT_MODEL=claude:sonnet FAST_MODEL=$team ;;
      claude) BIG_MODEL=claude:opus LIGHT_MODEL=claude:sonnet ;;
      sonnet) BIG_MODEL=claude:sonnet LIGHT_MODEL=claude:sonnet ;;
      qwen)   BIG_MODEL=unlimited:qwen/qwen4-35b LIGHT_MODEL=unlimited:qwen/qwen-3.8-27b ;;
      codex)  BIG_MODEL=codex:gpt-6.1-sol LIGHT_MODEL=codex:gpt-6-luna ;;
      mistral) BIG_MODEL=vibe:mistral-large-4-0 LIGHT_MODEL=vibe:mistral-large-4-0 ;;
      *) echo "unknown team $team"; exit 1 ;;
    esac
    export BIG_MODEL LIGHT_MODEL FAST_MODEL
    name=$RACE-$team-$round
    if [ -e "rom/states/$name.ds0" ]; then echo "$name: already done"; continue; fi
    echo "== $name $(date +%H:%M:%S)"
    tools/session.sh "$FROM" "$UNTIL" "$name" "$LIMIT"
  done
  first=$1; shift; set -- "$@" "$first"          # another team starts the next round
  round=$((round + 1))
done
.venv/bin/python -m tools.benchmark
