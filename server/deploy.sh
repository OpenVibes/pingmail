#!/bin/bash
# Copy the project to a server over SSH, build, run tests inside the image, then (re)start it.
# Usage: server/deploy.sh [ssh-host]   (default: $SMARTMAIL_HOST or "my-server")
set -euo pipefail
cd "$(dirname "$0")/.."
HOST="${1:-${SMARTMAIL_HOST:-my-server}}"
DIR="${SMARTMAIL_DIR:-Desktop/smartmail}"
rsync -az --delete --exclude .git --exclude .venv --exclude __pycache__ --exclude '*.egg-info' --exclude .pytest_cache \
  --exclude server/.env --exclude android/ --exclude site/ --exclude brand/ ./ "$HOST:$DIR/"
ssh "$HOST" bash -s -- "$DIR" "${SMARTMAIL_PORT:-8770}" <<'REMOTE'
set -euo pipefail
cd ~/"$1/server"; PORT="$2"
docker compose build -q
if ! docker run --rm --network none --entrypoint python smartmail-api -m pytest -q -p no:cacheprovider /src/tests > /tmp/smartmail-tests.log 2>&1; then
  tail -5 /tmp/smartmail-tests.log; echo "Tests failed, not restarting. See /tmp/smartmail-tests.log on the server."; exit 1
fi
tail -1 /tmp/smartmail-tests.log
docker compose up -d 2>&1 | tail -1
want=$(docker image inspect -f '{{.Id}}' smartmail-api); got=$(docker inspect -f '{{.Image}}' smartmail-api-1)
[ "$want" = "$got" ] || { echo "The running container isn't the new build."; exit 1; }
for _ in $(seq 1 20); do
  h=$(curl -fsS -m 3 "http://127.0.0.1:$PORT/api/v1/health" 2>/dev/null || true)
  case "$h" in *smartmail*) echo "$h"; exit 0;; esac
  sleep 2
done
echo "Smart Mail isn't answering on port $PORT (got: $h). Is another app using it? See: docker logs smartmail-api-1"; exit 1
REMOTE
