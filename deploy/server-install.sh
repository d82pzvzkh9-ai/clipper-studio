#!/usr/bin/env bash
# One-time server setup for Clipper Studio on a fresh Ubuntu 24.04 server (run as root from /opt/clipper-studio).
# Reads the user's own values from /root/clipper.env.in (written by cloud-init), generates every other secret,
# writes .env and starts the stack with HTTPS. Safe to re-run: existing secrets in .env are kept.
set -euo pipefail
cd "$(dirname "$0")/.."
IN=/root/clipper.env.in
# Plain KEY=value lines; values may contain any character (no shell evaluation).
if [ -f "$IN" ]; then while IFS= read -r l; do case "$l" in [A-Z]*=*) export "${l%%=*}=${l#*=}";; esac; done < "$IN"; fi

ufw allow OpenSSH >/dev/null; ufw allow 80 >/dev/null; ufw allow 443 >/dev/null; ufw --force enable >/dev/null

IP=$(curl -4fsS https://api.ipify.org || hostname -I | awk '{print $1}')
DOMAIN=${DOMAIN:-${IP//./-}.sslip.io}
rnd() { head -c "$1" /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'; }
old() { [ -f .env ] && grep -E "^$1=" .env | head -1 | cut -d= -f2- || true; }
keep() { local v; v=$(old "$1"); [ -n "$v" ] && echo "$v" || echo "$2"; }

ENCRYPTION_KEY=$(keep ENCRYPTION_KEY "$(head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '\n')")
TRANSCRIPTION_PROVIDER=local
[ -n "${OPENAI_API_KEY:-}" ] && TRANSCRIPTION_PROVIDER=openai

umask 077
cat > .env.new <<ENV
ENVIRONMENT=production
DOMAIN=$DOMAIN
API_BASE_URL=https://$DOMAIN
WEB_BASE_URL=https://$DOMAIN
CORS_ORIGINS=["https://$DOMAIN"]
POSTGRES_PASSWORD=$(keep POSTGRES_PASSWORD "$(rnd 24)")
ADMIN_PASSWORD=$(keep ADMIN_PASSWORD "${ADMIN_PASSWORD:-}")
ADMIN_TOKEN=$(keep ADMIN_TOKEN "$(rnd 32)")
SESSION_SECRET=$(keep SESSION_SECRET "$(rnd 32)")
ENCRYPTION_KEY=$ENCRYPTION_KEY
STORAGE_ROOT=/data/storage
WORK_DIR=/data/work
ANTHROPIC_API_KEY=$(keep ANTHROPIC_API_KEY "${ANTHROPIC_API_KEY:-}")
OPENAI_API_KEY=$(keep OPENAI_API_KEY "${OPENAI_API_KEY:-}")
TRANSCRIPTION_PROVIDER=$(keep TRANSCRIPTION_PROVIDER "$TRANSCRIPTION_PROVIDER")
META_APP_ID=$(old META_APP_ID)
META_APP_SECRET=$(old META_APP_SECRET)
GOOGLE_CLIENT_ID=$(old GOOGLE_CLIENT_ID)
GOOGLE_CLIENT_SECRET=$(old GOOGLE_CLIENT_SECRET)
TIKTOK_CLIENT_KEY=$(old TIKTOK_CLIENT_KEY)
TIKTOK_CLIENT_SECRET=$(old TIKTOK_CLIENT_SECRET)
TELEGRAM_BOT_TOKEN=$(old TELEGRAM_BOT_TOKEN)
TELEGRAM_CHAT_ID=$(old TELEGRAM_CHAT_ID)
ENV
grep -qE '^ADMIN_PASSWORD=.{10,}' .env.new || { rm -f .env.new; echo "Set ADMIN_PASSWORD (10+ characters) in $IN"; exit 1; }
mv .env.new .env
# The user's input file held their password and keys; they now live only in .env (mode 600).
rm -f "$IN"

docker compose --profile server up -d --build
echo "Clipper Studio: https://$DOMAIN" | tee /root/CLIPPER_URL.txt
