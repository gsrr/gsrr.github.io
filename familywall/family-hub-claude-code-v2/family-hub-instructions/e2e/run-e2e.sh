#!/bin/sh
# Browser E2E + persistence test against an ISOLATED compose project (familyhub-e2e, port 8081,
# its own volume). It never touches the production project or its postgres_data volume.
# Requirements on the host: Docker with Compose v2 and network access to pull images.
#
# e2e/compose.e2e.yaml switches the isolated backend to a file outbox (no real email) and a test
# registration config. Steps:
#   1. smoke flow with the shipped registration defaults (both modules, all six games)
#   2. one registration per game, each game enabled ALONE (backend recreated per game)
#   3. persistence after restart / force-recreate / down+up
set -eu
cd "$(dirname "$0")/.."

ENV_FILE=e2e/.env.e2e
P="docker compose -p familyhub-e2e --env-file $ENV_FILE -f compose.yaml -f e2e/compose.e2e.yaml"
PW_IMAGE=mcr.microsoft.com/playwright:v1.49.1-noble
BASE=http://localhost:8081
GAMES="number_sequence odd_one_out shape_matching moving_ball whack_a_mole bubble_pop"

if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<EOF
POSTGRES_DB=familyhub
POSTGRES_USER=familyhub
POSTGRES_PASSWORD=$(openssl rand -hex 32)
SESSION_SECRET=$(openssl rand -hex 32)
BIND_ADDRESS=127.0.0.1
HTTP_PORT=8081
APP_ORIGIN=$BASE
COOKIE_SECURE=false
EOF
  chmod 600 "$ENV_FILE"
fi

playwright() { docker run --rm --network host --ipc=host -e E2E_GAME="${E2E_GAME:-}" -v "$PWD/e2e:/e2e" -w /e2e "$PW_IMAGE" sh -c "$1"; }
check() { docker run --rm --network host -v "$PWD/e2e:/e2e" -w /e2e "$PW_IMAGE" node persistence-check.mjs "$BASE" "$1"; }

echo "== fresh isolated stack"
rm -rf e2e/outbox && mkdir -p e2e/outbox e2e/screenshots && chmod 777 e2e/outbox
$P down -v --remove-orphans >/dev/null 2>&1 || true
E2E_REG_CONFIG=registration.all.yaml $P up -d --build --wait

echo "== playwright: smoke flow"
playwright "npm install --no-audit --no-fund --silent && npx playwright test smoke.spec.ts"

echo "== playwright: realtime (WebSocket reconnect + offline recovery through nginx)"
playwright "npx playwright test realtime.spec.ts"

echo "== playwright: each canvas game enabled alone"
for g in $GAMES; do
  sed "s/games: \[.*\]/games: [$g]/" e2e/config/registration.all.yaml > "e2e/config/registration.$g.yaml"
  E2E_REG_CONFIG="registration.$g.yaml" $P up -d --force-recreate --no-deps --wait backend >/dev/null 2>&1
  E2E_GAME=$g playwright "npx playwright test games.spec.ts"
done
for g in $GAMES; do rm -f "e2e/config/registration.$g.yaml"; done
E2E_REG_CONFIG=registration.all.yaml $P up -d --force-recreate --no-deps --wait backend >/dev/null 2>&1

echo "== persistence"
check after-e2e
$P restart && $P up -d --wait >/dev/null
check after-restart
$P up -d --force-recreate --wait >/dev/null
check after-recreate
$P down && $P up -d --wait >/dev/null
check after-down-up

if [ "${KEEP_E2E_STACK:-0}" != "1" ]; then
  echo "== cleanup (isolated e2e project only)"
  $P down -v
  rm -rf e2e/outbox
fi
