#!/bin/sh
# One-command deployment of Family Hub (first install AND upgrade).
#
# Usage (run from anywhere; it works on the project folder that contains this script):
#   sh deploy/deploy.sh --origin https://family.example.com --caddy    # HTTPS set up automatically
#   sh deploy/deploy.sh --origin https://family.example.com            # behind your own HTTPS proxy
#   sh deploy/deploy.sh --origin http://192.168.1.20:8080 --lan        # plain HTTP on a home LAN
#
# Options:
#   --origin URL           address users type in the browser (required on first install)
#   --base-path /PATH      serve the app under a sub-path of the origin, e.g. /familywall ("/" = root)
#   --home-redirect URL    with --base-path and --caddy: redirect the domain's home page to URL
#   --port N               host port of the web app (default 8080)
#   --lan                  listen on all interfaces (BIND_ADDRESS=0.0.0.0); default 127.0.0.1
#   --registration MODE    canvas : Canvas game only, no email (default when no SMTP is configured)
#                          email  : Canvas game + email verification (needs EMAIL_*/SMTP_* in .env)
#   --interest-month YYYY-MM  enable automatic monthly interest from this month
#                          (first payment on the 1st of the following month)
#   --no-interest          disable automatic monthly interest
#   --caddy                install/configure Caddy as the HTTPS front end with an automatic
#                          Let's Encrypt certificate (root, Debian/Ubuntu; see deploy/caddy.sh)
#   --restore FILE        import a pg_dump file into a NEW, EMPTY database before starting
#   --yes                  do not ask for confirmation
#
# What it does:
#   1. checks Docker / Compose v2
#   2. creates .env on first install (random secrets) or keeps the existing one; applies the options
#   3. sets up the registration mode
#   4. existing data: takes a verified backup first (deploy/backup.sh)
#      --restore: imports the dump (only into an empty database)
#   5. docker compose up -d --build --wait (migrations run automatically, never destructive)
#   6. checks health and prints the active configuration
#   7. --caddy: sets up HTTPS (deploy/caddy.sh) and checks https://<domain>
# It never deletes volumes or data.
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)

ORIGIN="" PORT="" LAN=0 REG="" MONTH="" NOINT=0 RESTORE="" YES=0 CADDY=0 BASE_PATH="" HOME_URL=""
while [ $# -gt 0 ]; do
  case "$1" in
    --origin) ORIGIN=${2:?}; shift 2 ;;
    --base-path) BASE_PATH=${2:?}; shift 2 ;;
    --home-redirect) HOME_URL=${2:?}; shift 2 ;;
    --port) PORT=${2:?}; shift 2 ;;
    --lan) LAN=1; shift ;;
    --registration) REG=${2:?}; shift 2 ;;
    --interest-month) MONTH=${2:?}; shift 2 ;;
    --no-interest) NOINT=1; shift ;;
    --caddy) CADDY=1; shift ;;
    --restore) RESTORE=${2:?}; shift 2 ;;
    --yes|-y) YES=1; shift ;;
    -h|--help) sed -n '2,34p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- 1. prerequisites
say "checking prerequisites"
command -v docker > /dev/null || die "Docker is not installed"
docker compose version > /dev/null 2>&1 || die "Docker Compose v2 ('docker compose') is not available"
docker info > /dev/null 2>&1 || die "cannot talk to the Docker daemon (run as root or a docker-group user)"
[ -f compose.yaml ] && [ -f .env.example ] || die "run this inside the Family Hub project folder"
case "$REG" in ""|canvas|email) ;; *) die "--registration must be canvas or email" ;; esac
if [ -n "$MONTH" ]; then
  echo "$MONTH" | grep -Eq '^[0-9]{4}-(0[1-9]|1[0-2])$' || die "--interest-month must be YYYY-MM"
fi
if [ -n "$PORT" ]; then
  echo "$PORT" | grep -Eq '^[0-9]{2,5}$' || die "--port must be a number"
fi
if [ -n "$BASE_PATH" ] && [ "$BASE_PATH" != / ]; then
  echo "$BASE_PATH" | grep -Eq '^/[A-Za-z0-9_-]+$' || die "--base-path must look like /familywall"
fi
if [ -n "$HOME_URL" ]; then
  echo "$HOME_URL" | grep -Eq '^https?://[A-Za-z0-9.:/_-]+$' || die "--home-redirect must be a plain http(s) URL"
fi
if [ "$CADDY" = 1 ] && [ "$LAN" = 1 ]; then
  die "--caddy and --lan do not go together (Caddy is the public entry; the app stays on 127.0.0.1)"
fi
if [ -n "$RESTORE" ]; then
  [ -f "$RESTORE" ] || die "dump file not found: $RESTORE"
  RESTORE=$(cd "$(dirname "$RESTORE")" && pwd)/$(basename "$RESTORE")
fi

# ---------------------------------------------------------------- 2. .env
random_hex() {
  if command -v openssl > /dev/null; then openssl rand -hex 32
  else head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; fi
}
# set KEY=VALUE in .env (replace or append); values here never contain '|'
set_env() {
  if grep -q "^$1=" .env; then
    sed -i "s|^$1=.*|$1=$2|" .env
  else
    printf '%s=%s\n' "$1" "$2" >> .env
  fi
}
get_env() { sed -n "s/^$1=//p" .env | tail -n 1; }

FIRST_INSTALL=0
if [ ! -f .env ]; then
  [ -n "$ORIGIN" ] || die "first install: --origin is required (e.g. --origin https://family.example.com)"
  say "creating .env with new random secrets"
  cp .env.example .env
  set_env POSTGRES_PASSWORD "$(random_hex)"
  set_env SESSION_SECRET "$(random_hex)"
  FIRST_INSTALL=1
else
  say "keeping the existing .env (secrets are never changed)"
  [ -n "$(get_env POSTGRES_PASSWORD)" ] && [ -n "$(get_env SESSION_SECRET)" ] || die ".env has no POSTGRES_PASSWORD/SESSION_SECRET"
fi
chmod 600 .env

if [ -n "$ORIGIN" ]; then
  echo "$ORIGIN" | grep -Eq '^https?://[^/]+$' || die "--origin must look like https://host or http://host:port (no path)"
  set_env APP_ORIGIN "$ORIGIN"
  case "$ORIGIN" in
    https://*) set_env COOKIE_SECURE true ;;
    *) set_env COOKIE_SECURE false ;;
  esac
fi
if [ "$BASE_PATH" = / ]; then set_env APP_BASE_PATH ""
elif [ -n "$BASE_PATH" ]; then set_env APP_BASE_PATH "$BASE_PATH"; fi
[ -n "$HOME_URL" ] && set_env HOME_REDIRECT_URL "$HOME_URL"
[ -n "$PORT" ] && set_env HTTP_PORT "$PORT"
if [ "$LAN" = 1 ]; then set_env BIND_ADDRESS 0.0.0.0
elif [ "$FIRST_INSTALL" = 1 ]; then set_env BIND_ADDRESS 127.0.0.1; fi
if [ -n "$MONTH" ]; then
  set_env BANK_INTEREST_AUTO_ENABLED true
  set_env BANK_INTEREST_FIRST_MONTH "$MONTH"
elif [ "$NOINT" = 1 ]; then
  set_env BANK_INTEREST_AUTO_ENABLED false
fi

# ---------------------------------------------------------------- 3. registration mode
EMAIL_BACKEND=$(get_env EMAIL_BACKEND)
if [ -z "$REG" ]; then
  if [ -f compose.override.yaml ] && [ -f registration.local.yaml ]; then REG=keep
  elif [ "$EMAIL_BACKEND" = smtp ]; then REG=email
  else REG=canvas; fi
fi
case "$REG" in
  canvas)
    say "registration: Canvas game only (no email verification)"
    [ -f registration.local.yaml ] || cp deploy/registration.local.example.yaml registration.local.yaml
    [ -f compose.override.yaml ] || cp deploy/compose.override.example.yaml compose.override.yaml
    ;;
  email)
    say "registration: Canvas game + email verification"
    [ "$EMAIL_BACKEND" = smtp ] && [ -n "$(get_env SMTP_HOST)" ] && [ -n "$(get_env EMAIL_FROM)" ] \
      || die "email verification needs EMAIL_BACKEND=smtp, SMTP_HOST and EMAIL_FROM in .env"
    if [ -f compose.override.yaml ] && grep -q registration.local.yaml compose.override.yaml; then
      mv compose.override.yaml "compose.override.yaml.disabled-$(date +%Y%m%d%H%M%S)"
      echo "   (moved the canvas-only override aside; the shipped config with email is used)"
    fi
    ;;
  keep) say "registration: keeping the existing compose.override.yaml / registration.local.yaml" ;;
esac

docker compose config --quiet || die "docker compose configuration is invalid (check .env)"
if [ "$CADDY" = 1 ]; then
  sh deploy/caddy.sh --check || die "HTTPS checks failed (nothing was deployed)"
fi

# ---------------------------------------------------------------- summary + confirmation
APP_ORIGIN=$(get_env APP_ORIGIN)
APP_BASE_PATH=$(get_env APP_BASE_PATH)
BIND=$(get_env BIND_ADDRESS)
HTTP_PORT=$(get_env HTTP_PORT)
INTEREST="off"
[ "$(get_env BANK_INTEREST_AUTO_ENABLED)" = true ] && INTEREST="on, from $(get_env BANK_INTEREST_FIRST_MONTH)"
say "about to deploy"
cat <<EOF
   folder        : $ROOT
   compose project: $(basename "$ROOT")
   browser URL   : $APP_ORIGIN$APP_BASE_PATH
   listens on    : ${BIND:-127.0.0.1}:${HTTP_PORT:-8080}
   https cookies : $(get_env COOKIE_SECURE)
   registration  : $REG
   auto interest : $INTEREST
   restore dump  : ${RESTORE:-no}
   https (Caddy) : $([ "$CADDY" = 1 ] && echo "set up by this script" || echo "not managed by this script")
EOF
if [ "$YES" != 1 ]; then
  printf 'Continue? [y/N] '
  read -r ans
  case "$ans" in y|Y|yes) ;; *) die "cancelled" ;; esac
fi

# ---------------------------------------------------------------- 4. data: backup / restore
say "starting the database"
docker compose up -d --wait db
HAS_SCHEMA=$(echo "select to_regclass('public.alembic_version') is not null" \
  | docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA' | tr -d '[:space:]')
if [ -n "$RESTORE" ]; then
  [ "$HAS_SCHEMA" = f ] || die "--restore only imports into an EMPTY database; this one already has data (nothing was changed)"
  say "importing $RESTORE"
  docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < "$RESTORE"
  echo "   import ok"
elif [ "$HAS_SCHEMA" = t ]; then
  say "existing data found: backing it up before the upgrade"
  sh deploy/backup.sh
fi

# ---------------------------------------------------------------- 5. build + start
say "building and starting (database migrations run automatically)"
docker compose up -d --build --wait

# ---------------------------------------------------------------- 6. checks
say "checking"
docker compose ps --format '   {{.Service}}: {{.Status}}'
HEALTH=$(docker compose exec -T frontend wget -qO- http://127.0.0.1/api/health || true)
echo "   health: $HEALTH"
echo "$HEALTH" | grep -q '"database":"ok"' || die "health check failed (docker compose logs backend)"
VERSION=$(docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"' | tr -d '[:space:]')
echo "   database schema: $VERSION"
echo "   registration: $(docker compose exec -T frontend wget -qO- http://127.0.0.1/api/auth/registration/config)"

# ---------------------------------------------------------------- 7. HTTPS
if [ "$CADDY" = 1 ]; then
  sh deploy/caddy.sh || die "the app is running, but HTTPS is not ready yet (see above; rerun: sh deploy/caddy.sh)"
fi

say "done"
cat <<EOF
   Open $APP_ORIGIN$APP_BASE_PATH and register the first account (no default accounts exist).
   Backups : sh deploy/backup.sh   (copy the files to another machine)
   Logs    : docker compose logs -f backend
EOF
case "$APP_ORIGIN" in
  https://*)
    if [ "$CADDY" != 1 ]; then
      echo "   HTTPS: run 'sh deploy/caddy.sh' (Caddy, automatic certificate), or point your own reverse proxy"
      echo "          to ${BIND:-127.0.0.1}:${HTTP_PORT:-8080} (deploy/Caddyfile.example)."
    fi ;;
  *) echo "   Note: plain HTTP. Logins are not encrypted and Family Location will not work; use HTTPS for real use." ;;
esac
