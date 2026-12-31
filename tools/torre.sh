#!/bin/sh
# Copy the code to another computer, restart the bridge there and keep port 7790 forwarded.
# Usage: tools/torre.sh [savestate]. The address is read from .remote.env (REMOTE_HOST=user@host, REMOTE_KEY=path).
# The model keys stay on this computer: only the emulator runs on the other one.
cd "$(dirname "$0")/.." || exit 1
[ -f .remote.env ] && . ./.remote.env
: "${REMOTE_HOST:?set REMOTE_HOST=user@host in .remote.env}"
KEY="ssh -o BatchMode=yes -o ConnectTimeout=10${REMOTE_KEY:+ -i $REMOTE_KEY -o IdentitiesOnly=yes}"
mkdir -p logs
SKIP="--exclude .venv --exclude logs --exclude rom --exclude __pycache__ --exclude .pytest_cache --exclude experiments --exclude .git --exclude .remote.env"
THERE="$REMOTE_HOST:Desarrollo/poke-platinum/"
# never overwrite work done on the other computer
newer=$(rsync -acniu -e "$KEY" $SKIP "$THERE" ./) || exit 1
newer=$(echo "$newer" | grep '^>f')
if [ -n "$newer" ] && [ "$FORCE" != 1 ]; then
  echo "stopped, nothing copied: these files are newer or only exist on $REMOTE_HOST (FORCE=1 overwrites them):"
  echo "$newer"
  exit 1
fi
rsync -a -e "$KEY" $SKIP ./ "$THERE" || exit 1
$KEY "$REMOTE_HOST" "cd ~/Desarrollo/poke-platinum && tools/bridge.sh '${1:-rom/states/bedroom.ds0}' < /dev/null" || exit 1
if ! curl -sf -m 4 localhost:7790/ping > /dev/null; then
  setsid nohup $KEY -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -L 127.0.0.1:7790:127.0.0.1:7790 "$REMOTE_HOST" > logs/tunnel.log 2>&1 < /dev/null &
  sleep 2
fi
curl -s -m 5 localhost:7790/ping && echo
