#!/bin/sh
# Isolated test environment for the External API proof of concept.
# Separate Compose project "familyhub-apitest", own database volume, http://localhost:8082 bound to
# 127.0.0.1 only (not reachable from the network; use an SSH tunnel to try it from a laptop).
#
#   sh e2e/api-test-env.sh up            # build, start, seed test data, act as alice_api (banker)
#   sh e2e/api-test-env.sh as bob        # switch the API identity: alice | bob | carol | eve
#   sh e2e/api-test-env.sh ids           # print the seeded ids
#   sh e2e/api-test-env.sh down          # stop and DELETE this test project's data
#
# Swagger UI: http://localhost:8082/api/v1/docs   Schema: http://localhost:8082/api/v1/openapi.json
set -eu
cd "$(dirname "$0")/.."

ENV_FILE=e2e/.env.apitest
IDS_FILE=e2e/.apitest-ids.env
WHO_FILE=e2e/.apitest-identity.env
PORT=8082
P="docker compose -p familyhub-apitest --env-file $ENV_FILE --env-file $WHO_FILE -f compose.yaml -f e2e/compose.apitest.yaml"

ensure_env() {
  if [ ! -f "$ENV_FILE" ]; then
    cat > "$ENV_FILE" <<EOF
POSTGRES_DB=familyhub
POSTGRES_USER=familyhub
POSTGRES_PASSWORD=$(openssl rand -hex 32)
SESSION_SECRET=$(openssl rand -hex 32)
BIND_ADDRESS=127.0.0.1
HTTP_PORT=$PORT
APP_ORIGIN=http://localhost:$PORT
COOKIE_SECURE=false
PUBLIC_BASE_URL=http://localhost:$PORT
EOF
    chmod 600 "$ENV_FILE"
  fi
  [ -f "$WHO_FILE" ] || printf 'EXTERNAL_API_TEST_USER_ID=\nEXTERNAL_API_TEST_FAMILY_ID=\n' > "$WHO_FILE"
}

seed() {
  $P exec -T -w /app -e PYTHONPATH=/app backend python - < e2e/api_seed.py > "$IDS_FILE"
  cat "$IDS_FILE"
}

act_as() {
  . "./$IDS_FILE"
  case "$1" in
    alice) U=$ALICE_ID F=$FAMILY_ID ;;
    bob) U=$BOB_ID F=$FAMILY_ID ;;
    carol) U=$CAROL_ID F=$FAMILY_ID ;;
    eve) U=$EVE_ID F=$EVE_FAMILY_ID ;;
    *) echo "unknown identity: $1 (alice|bob|carol|eve)" >&2; exit 2 ;;
  esac
  printf 'EXTERNAL_API_TEST_USER_ID=%s\nEXTERNAL_API_TEST_FAMILY_ID=%s\n' "$U" "$F" > "$WHO_FILE"
  $P up -d --no-deps --force-recreate --wait backend > /dev/null 2>&1
  echo "external API now acts as: $1 (user $U, family $F)"
}

case "${1:-}" in
  up)
    ensure_env
    $P up -d --build --wait
    seed
    act_as alice
    echo "Swagger UI: http://localhost:$PORT/api/v1/docs"
    ;;
  as) ensure_env; act_as "${2:?alice|bob|carol|eve}" ;;
  ids) cat "$IDS_FILE" ;;
  down)
    ensure_env
    $P down -v --remove-orphans
    rm -f "$IDS_FILE" "$WHO_FILE"
    ;;
  *) sed -n '2,13p' "$0"; exit 2 ;;
esac
