#!/usr/bin/env bash
# Set one setting and restart: deploy/set-env.sh META_APP_ID 1234567890
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# -eq 2 ] || { echo "usage: deploy/set-env.sh NAME VALUE"; exit 1; }
[[ "$1" =~ ^[A-Z][A-Z0-9_]*$ ]] || { echo "invalid name"; exit 1; }
if grep -qE "^$1=" .env; then
  tmp=$(mktemp); awk -v k="$1" -v v="$2" 'BEGIN{FS=OFS="="} $1==k{print k"="v; next} {print}' .env > "$tmp" && cat "$tmp" > .env && rm -f "$tmp"
else
  echo "$1=$2" >> .env
fi
docker compose --profile server up -d
echo "$1 opgeslagen, Clipper Studio herstart."
