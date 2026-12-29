#!/bin/sh
# HTTPS for Family Hub with Caddy: installs Caddy (Debian/Ubuntu), writes /etc/caddy/Caddyfile,
# and lets Caddy obtain and renew a Let's Encrypt certificate automatically.
#
# Usage (as root, in the project folder or anywhere):
#   sh deploy/caddy.sh              # set up HTTPS for APP_ORIGIN from .env
#   sh deploy/caddy.sh --check      # only run the checks, change nothing
# deploy.sh --caddy runs "--check" before deploying and the full setup afterwards.
#
# Requirements:
#   - APP_ORIGIN in .env is https://<domain> (no IP address, no port)
#   - the domain's DNS points to this host; ports 80 and 443 reachable from the Internet
#   - ports 80/443 not used by another program (nginx, Apache, ...)
# With APP_BASE_PATH (e.g. /familywall) in .env the app is served under that path only, and the rest
# of the domain redirects to HOME_REDIRECT_URL (or to the app when that is empty).
# It adds www.<domain> (redirect to <domain>) when that name resolves to the same address.
# An existing /etc/caddy/Caddyfile is backed up; a custom one written by someone else is never
# overwritten (the script stops and prints the block to add by hand).
#
# Testing only: CADDY_TLS_INTERNAL=1 uses Caddy's local CA instead of Let's Encrypt.
set -eu
cd "$(dirname "$0")/.."

CHECK_ONLY=0
case "${1:-}" in
  --check) CHECK_ONLY=1 ;;
  "") ;;
  -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
  *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
esac

say() { printf '\n== %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
CADDYFILE=/etc/caddy/Caddyfile
MARK="# managed by Family Hub deploy/caddy.sh"

# ---------------------------------------------------------------- checks (change nothing)
say "HTTPS (Caddy): checking"
[ -f .env ] || die "no .env yet: run deploy/deploy.sh first"
ORIGIN=$(sed -n 's/^APP_ORIGIN=//p' .env | tail -n 1)
PORT=$(sed -n 's/^HTTP_PORT=//p' .env | tail -n 1); PORT=${PORT:-8080}
BIND=$(sed -n 's/^BIND_ADDRESS=//p' .env | tail -n 1); BIND=${BIND:-127.0.0.1}
BASE=$(sed -n 's/^APP_BASE_PATH=//p' .env | tail -n 1)
HOME_URL=$(sed -n 's/^HOME_REDIRECT_URL=//p' .env | tail -n 1)
if [ -n "$BASE" ]; then
  echo "$BASE" | grep -Eq '^/[A-Za-z0-9_-]+$' || die "APP_BASE_PATH must look like /familywall (now: '$BASE')"
fi
if [ -n "$HOME_URL" ]; then
  [ -n "$BASE" ] || die "HOME_REDIRECT_URL needs APP_BASE_PATH (otherwise the app itself is the home page)"
  echo "$HOME_URL" | grep -Eq '^https?://[A-Za-z0-9.:/_-]+$' || die "HOME_REDIRECT_URL is not a plain http(s) URL: $HOME_URL"
fi
case "$ORIGIN" in
  https://*) HOST=${ORIGIN#https://} ;;
  *) die "APP_ORIGIN must start with https:// for --caddy (now: '${ORIGIN}')" ;;
esac
case "$HOST" in
  *:*) die "APP_ORIGIN must not contain a port for --caddy (Let's Encrypt needs 80/443): $ORIGIN" ;;
  localhost|*.local|*.localhost) die "Let's Encrypt cannot issue a certificate for $HOST" ;;
esac
echo "$HOST" | grep -Eq '^[0-9.]+$' && die "Let's Encrypt needs a domain name, not an IP address: $HOST"
echo "$HOST" | grep -Eq '^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$' || die "not a valid domain name: $HOST"
[ "$(id -u)" = 0 ] || die "run as root (installs a package and writes $CADDYFILE)"

if ! command -v caddy > /dev/null; then
  grep -Eqi '^(ID|ID_LIKE)=.*(debian|ubuntu)' /etc/os-release 2> /dev/null \
    || die "automatic Caddy install supports Debian/Ubuntu only; install Caddy yourself, then rerun"
fi

HOST_IP=$(getent ahostsv4 "$HOST" 2> /dev/null | awk 'NR==1{print $1}')
[ -n "$HOST_IP" ] || die "$HOST does not resolve in DNS yet; point it to this server first"
WWW=""
case "$HOST" in
  www.*) ;;
  *.*.*) ;;   # a subdomain such as family.example.com: no www
  *)
    WWW_IP=$(getent ahostsv4 "www.$HOST" 2> /dev/null | awk 'NR==1{print $1}')
    [ -n "$WWW_IP" ] && [ "$WWW_IP" = "$HOST_IP" ] && WWW="www.$HOST"
    ;;
esac

# ports 80/443 must be free or already used by Caddy
if command -v ss > /dev/null; then
  BUSY=$(ss -ltnpH 2> /dev/null | awk '$4 ~ /:(80|443)$/' | grep -v '"caddy"' || true)
  [ -z "$BUSY" ] || die "ports 80/443 are used by another program; stop it first:
$BUSY"
else
  echo "   (ss not found: port check skipped)"
fi

# the block this script writes
if [ -n "$BASE" ]; then
  # temporary (302) redirects: browsers do not cache them, so this can be changed later.
  # @old: bookmarks from when the app was served at the domain root.
  SITE="    redir $BASE $BASE/ 302
    @old path /families/* /login /register
    redir @old $BASE{uri} 302
    handle_path $BASE/* {
        reverse_proxy 127.0.0.1:$PORT
    }
    handle {
        redir * ${HOME_URL:-$BASE/} 302
    }"
else
  SITE="    reverse_proxy 127.0.0.1:$PORT"
fi
BLOCK="$HOST {
$SITE${CADDY_TLS_INTERNAL:+
    tls internal}
}"
[ -n "$WWW" ] && BLOCK="$BLOCK
$WWW {
    redir https://$HOST{uri} permanent${CADDY_TLS_INTERNAL:+
    tls internal}
}"

# an existing Caddyfile: ours, the package default, or one that already serves this site -> replace
# (with backup); anything else is someone's own configuration -> stop
CF_STATE=new
if [ -f "$CADDYFILE" ]; then
  if grep -qF "$MARK" "$CADDYFILE"; then CF_STATE=ours
  elif grep -q 'The Caddyfile is an easy way to configure your Caddy web server' "$CADDYFILE"; then CF_STATE=default
  elif grep -qE "^$HOST[[:space:]]*\{" "$CADDYFILE" && grep -qE "reverse_proxy[[:space:]]+127\.0\.0\.1:$PORT\$" "$CADDYFILE" \
       && [ "$(grep -cE '^[^#[:space:]].*\{[[:space:]]*$' "$CADDYFILE")" -le 2 ]; then CF_STATE=same-site
  else
    die "$CADDYFILE contains other sites; it is not changed. Add this block yourself, then run 'systemctl reload caddy':
$BLOCK"
  fi
fi

echo "   domain        : $HOST${WWW:+ (+ $WWW redirect)}"
echo "   resolves to   : $HOST_IP (must be this server's public address)"
echo "   forwards to   : 127.0.0.1:$PORT${BASE:+ (only $BASE/)}"
[ -z "$BASE" ] || echo "   home page     : redirects to ${HOME_URL:-$BASE/}"
echo "   caddy         : $(command -v caddy > /dev/null && caddy version | cut -d' ' -f1 || echo 'not installed: will be installed')"
echo "   $CADDYFILE: $CF_STATE"
[ "$BIND" = 127.0.0.1 ] || echo "   warning: the app also listens on $BIND:$PORT; with Caddy it should be 127.0.0.1 (drop --lan)"
[ "$CHECK_ONLY" = 1 ] && { echo "   checks ok"; exit 0; }

# ---------------------------------------------------------------- install
if ! command -v caddy > /dev/null; then
  say "installing Caddy (official package repository)"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -y -q debian-keyring debian-archive-keyring apt-transport-https curl gnupg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
    | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
    > /etc/apt/sources.list.d/caddy-stable.list
  chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q
  apt-get install -y -q caddy
fi
command -v curl > /dev/null || { apt-get install -y -q curl; }

# ---------------------------------------------------------------- Caddyfile
say "writing $CADDYFILE"
mkdir -p /etc/caddy
TMP=$(mktemp)
printf '%s\n%s\n' "$MARK" "$BLOCK" > "$TMP"
caddy validate --adapter caddyfile --config "$TMP" > /dev/null 2>&1 \
  || { caddy validate --adapter caddyfile --config "$TMP"; rm -f "$TMP"; die "generated Caddyfile is invalid"; }
if [ -f "$CADDYFILE" ] && cmp -s "$TMP" "$CADDYFILE"; then
  echo "   unchanged"
  rm -f "$TMP"
else
  if [ -f "$CADDYFILE" ]; then
    BAK="$CADDYFILE.bak-$(date +%Y%m%d%H%M%S)"
    cp -p "$CADDYFILE" "$BAK"
    echo "   previous file saved as $BAK"
  fi
  cat "$TMP" > "$CADDYFILE"
  rm -f "$TMP"
  chmod 644 "$CADDYFILE"
fi
sed 's/^/   | /' "$CADDYFILE"

# ---------------------------------------------------------------- start / reload
say "starting Caddy"
systemctl enable caddy > /dev/null 2>&1 || true
if systemctl is-active --quiet caddy; then systemctl reload caddy; else systemctl start caddy; fi

# ---------------------------------------------------------------- verify
say "waiting for the certificate and checking https://$HOST$BASE (up to 2 minutes)"
CURL_TLS=""
[ -n "${CADDY_TLS_INTERNAL:-}" ] && CURL_TLS="-k"
OK=0 i=0
while [ $i -lt 24 ]; do
  if curl -sf $CURL_TLS -m 5 --resolve "$HOST:443:127.0.0.1" "https://$HOST$BASE/api/health" 2> /dev/null | grep -q '"database":"ok"'; then
    OK=1; break
  fi
  i=$((i + 1)); sleep 5
done
if [ "$OK" != 1 ]; then
  journalctl -u caddy -n 25 --no-pager 2> /dev/null | sed 's/^/   | /' || true
  die "https://$HOST$BASE is not working yet. Usual causes: ports 80/443 closed in the firewall /
AWS Security Group, or DNS not pointing to this server. Fix it and rerun: sh deploy/caddy.sh"
fi
echo "   https://$HOST$BASE/api/health ok (certificate trusted)"
if [ -n "$BASE" ]; then
  echo "   https://$HOST/ redirects to $(curl -s $CURL_TLS -m 5 -o /dev/null -w '%{redirect_url}' --resolve "$HOST:443:127.0.0.1" "https://$HOST/")"
fi
if command -v openssl > /dev/null; then
  echo "   certificate: $(echo | openssl s_client -connect 127.0.0.1:443 -servername "$HOST" 2> /dev/null \
    | openssl x509 -noout -issuer -enddate 2> /dev/null | tr '\n' ' ')"
fi
echo "   Caddy renews the certificate automatically. Logs: journalctl -u caddy"
