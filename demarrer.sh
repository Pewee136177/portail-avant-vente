#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  "") seed=(--demo) ;;
  --vide) seed=() ;;
  *) echo "Usage : bash demarrer.sh [--vide]" >&2; exit 2 ;;
esac
docker compose version >/dev/null || { echo "Installer Docker Engine et le module Docker Compose sur Ubuntu." >&2; exit 1; }
python3 scripts/configurer.py
docker compose config -q
docker compose up -d --build web
for ((i=0;i<60;i++)); do
  if docker compose exec -T web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/sante/',timeout=2)" >/dev/null 2>&1; then break; fi
  sleep 2
done
docker compose exec -T web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/sante/',timeout=4)"
docker compose exec -T web python manage.py init_portail "${seed[@]}"
docker compose exec web python manage.py premier_admin
echo "Portail prêt. Consulter le port AV_PORT dans .env (8080 à la première installation)."
