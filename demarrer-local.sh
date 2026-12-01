#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-}" in "") seed=(--demo) ;; --vide) seed=() ;; *) echo "Usage : bash demarrer-local.sh [--vide]" >&2; exit 2 ;; esac
umask 077
python3 scripts/configurer.py
set -a
. ./.env
set +a
python3 -c 'import sys; sys.exit("Python 3.12 ou 3.13 requis pour le mode local.") if sys.version_info[:2] not in ((3,12),(3,13)) else None'
if [ ! -x .venv/bin/python ]; then python3 -m venv .venv; fi
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
export AV_DATABASE=sqlite AV_SQLITE_PATH="$PWD/essai.sqlite3"
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py init_portail "${seed[@]}"
.venv/bin/python manage.py premier_admin
exec .venv/bin/gunicorn --bind "${AV_BIND}:${AV_PORT}" --workers 1 --threads 1 portail.wsgi:application
