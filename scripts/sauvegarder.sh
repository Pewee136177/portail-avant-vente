#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p sauvegardes
temp=$(mktemp sauvegardes/portail-XXXXXXXX)
trap 'rm -f -- "$temp"' EXIT
docker compose exec -T db pg_dump -U postgres -d portail -Fc > "$temp"
dest="sauvegardes/$(date -u +%Y%m%dT%H%M%SZ)-$(basename "$temp").dump"
mv -- "$temp" "$dest"
echo "$dest"
