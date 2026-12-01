#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in
  "") seed=(--demo) ;;
  --vide) seed=() ;;
  *) echo "Usage : bash demarrer.sh [--vide]" >&2; exit 2 ;;
esac
engine=(docker)
if [[ ${AV_DOCKER_SUDO:-0} == 1 ]]; then engine=(sudo -H -- docker --host unix:///var/run/docker.sock); fi
compose() { "${engine[@]}" compose "$@"; }
compose version >/dev/null || { echo 'Relancer avec bash installer.sh pour installer les prérequis.' >&2; exit 1; }
if [[ ! -e .env ]]; then
    data=$("${engine[@]}" volume ls --filter "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME:-atelier-av}" --filter 'label=com.docker.compose.volume=donnees' --format '{{.Name}}')
    if [[ -n $data ]]; then
        echo "Le volume PostgreSQL $data existe. Restaurer son fichier .env dans ce dossier avant de relancer." >&2
        exit 1
    fi
fi
python3 scripts/configurer.py
compose config -q
# Comparer au port déjà publié pour permettre la relance d’un portail en service.
current=$(compose port web 8000 2>/dev/null || true)
compose config --format json | python3 scripts/acces_http.py verifier-port "$current"
if ! compose up -d --build web; then
    echo "Démarrage interrompu. Diagnostic : ${engine[*]} compose logs --tail=80 db migrate web" >&2
    exit 1
fi
published=$(compose port web 8000)
python3 scripts/acces_http.py attendre "$published"
compose exec -T web python manage.py init_portail "${seed[@]}"
if [[ -t 0 && -t 1 ]]; then
    compose exec web python manage.py premier_admin
else
    compose exec -T web python manage.py premier_admin </dev/null
fi
python3 scripts/acces_http.py afficher "$published"
