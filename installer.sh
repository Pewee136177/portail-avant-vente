#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
    cat <<'TXT'
Installer Atelier AV sur Ubuntu Server

  bash installer.sh [--verifier] [--vide] [--ssh] [--dossier CHEMIN]

  --verifier       Afficher les prérequis, sans écrire ni installer. Code 0 si prêts, 1 si incomplets.
  --vide           Initialiser uniquement l’équipe, sans ajouter le catalogue fictif.
  --ssh            Cloner le dépôt privé avec la clé GitHub de l’utilisateur (HTTPS par défaut).
  --dossier        Utiliser un projet existant ou cloner dans ce dossier.
  --aide, --help   Afficher cette aide.

Lancer depuis une session SSH interactive avec un compte habilité à utiliser sudo, ou en root.
TXT
}
fail() { printf 'Installation interrompue. %s\n' "$*" >&2; exit 1; }
script=$(realpath -- "${BASH_SOURCE[0]}")
# Même si sudo a été placé devant le script, cloner et créer .env avec le compte de l’opérateur.
if (( EUID == 0 )) && [[ -n ${SUDO_USER:-} && $SUDO_USER != root ]]; then
    exec sudo -H -u "$SUDO_USER" -- bash "$script" "$@"
fi
check_only=0
destination=''
repo='https://github.com/Pewee136177/portail-avant-vente.git'
startup=()
while (($#)); do
    case $1 in
        --aide|--help|-h) usage; exit 0 ;;
        --verifier) check_only=1 ;;
        --vide) startup=(--vide) ;;
        --ssh) repo='git@github.com:Pewee136177/portail-avant-vente.git' ;;
        --dossier) (($# >= 2)) && [[ -n $2 && $2 != --* ]] || { usage >&2; exit 2; }; destination=$2; shift ;;
        *) usage >&2; exit 2 ;;
    esac
    shift
done
is_project() { [[ -f $1/compose.yaml && -f $1/demarrer.sh && -f $1/scripts/configurer.py && -f $1/atelier/models.py ]]; }
[[ -r /etc/os-release ]] || fail 'Impossible de reconnaître le système.'
# shellcheck source=/dev/null
. /etc/os-release
[[ ${ID:-} == ubuntu ]] || fail "Ubuntu Server est requis. Système détecté : ${PRETTY_NAME:-inconnu}."
for cmd in dpkg dpkg-query apt-get apt-cache; do command -v "$cmd" >/dev/null || fail "$cmd est requis sur cet hôte Ubuntu."; done
printf 'Hôte : %s (%s)\n' "$PRETTY_NAME" "$(dpkg --print-architecture)"
if [[ -z $destination ]]; then
    if is_project "$(dirname -- "$script")"; then destination=$(dirname -- "$script"); else destination=$PWD/portail-avant-vente; fi
fi
destination=$(realpath -m -- "$destination")
if ! is_project "$destination" && [[ -e $destination ]]; then
    [[ -d $destination && -r $destination && -w $destination && -z $(ls -A -- "$destination") ]] || fail "Le dossier $destination contient déjà d’autres fichiers ou est inaccessible. Choisir --dossier CHEMIN."
fi
if is_project "$destination"; then
    [[ -w $destination && ( ! -e $destination/.env || -r $destination/.env ) ]] || fail "Vérifier les droits de ton compte sur $destination et son fichier .env."
    printf 'Sources présentes dans %s\n' "$destination"
else
    printf 'Sources à cloner dans %s (un accès au dépôt GitHub privé sera nécessaire).\n' "$destination"
fi

as_root=()
if (( EUID != 0 )); then as_root=(sudo); fi
installed() { [[ $(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null || true) == installed ]]; }
has_candidate() { LC_ALL=C apt-cache policy "$1" | awk '$1 == "Candidate:" && $2 != "(none)" { found=1 } END { exit !found }'; }
has_compose() {
    local version
    version=$(docker compose version --short 2>/dev/null) && [[ $version =~ ^v?([0-9]+)\. ]] && (( BASH_REMATCH[1] >= 2 ))
}
# Le portail doit rester sur le serveur qui exécute l’installation, y compris avec Docker rootless.
if command -v docker >/dev/null; then
    endpoint=${DOCKER_HOST:-}
    if [[ -n ${DOCKER_CONTEXT:-} || -z $endpoint ]]; then endpoint=$(docker context inspect --format '{{.Endpoints.docker.Host}}' 2>/dev/null || true); fi
    case "$endpoint" in ''|unix://*) ;; *) fail "Le contexte Docker vise un autre hôte ($endpoint). Choisir un contexte Docker local." ;; esac
fi
snap_engine=0
if [[ $(command -v docker || true) == /snap/bin/docker ]]; then snap_engine=1; fi
packages=()
command -v git >/dev/null || packages+=(git)
if [[ $repo == git@* ]] && ! is_project "$destination" && ! command -v ssh >/dev/null; then
    packages+=(openssh-client)
fi
command -v python3 >/dev/null || packages+=(python3)
installed ca-certificates || packages+=(ca-certificates)
engine=docker.io; compose=docker-compose-v2; buildx=docker-buildx
if installed docker-ce || installed docker-ce-cli; then engine=docker-ce; compose=docker-compose-plugin; buildx=docker-buildx-plugin; fi
refresh_snap=0
if (( snap_engine )); then
    if ! has_compose || ! docker buildx version >/dev/null 2>&1; then refresh_snap=1; fi
else
    if ! command -v docker >/dev/null || { [[ ! -x /usr/bin/dockerd && ! -x /usr/sbin/dockerd ]] && ! docker info >/dev/null 2>&1 && ! installed "$engine"; }; then packages+=("$engine"); fi
    has_compose || packages+=("$compose")
    docker buildx version >/dev/null 2>&1 || packages+=("$buildx")
fi
if installed podman-docker; then fail 'La commande docker est fournie par podman-docker. Ce portail utilise Docker Engine. Le remplacement de ce paquet se décide sur le serveur.'; fi
if ((${#packages[@]})); then printf 'Paquets à installer : %s\n' "${packages[*]}"; elif (( ! refresh_snap )); then printf 'Git, Python 3, certificats, Docker Engine, Compose et Buildx sont présents.\n'; fi
if (( refresh_snap )); then printf 'Le paquet Snap Docker doit être actualisé pour Compose et Buildx.\n'; fi

if (( check_only )); then
    ready=0
    if ! docker info >/dev/null 2>&1; then
        if (( EUID != 0 )) && command -v sudo >/dev/null && sudo -n -- docker --host unix:///var/run/docker.sock info >/dev/null 2>&1; then
            printf 'Moteur Docker accessible avec sudo.\n'
        else printf 'Moteur Docker arrêté, absent ou nécessitant un mot de passe sudo.\n'; ready=1; fi
    else printf 'Moteur Docker accessible.\n'; fi
    if ((${#packages[@]} || refresh_snap)); then ready=1; fi
    exit "$ready"
fi
[[ -t 0 && -t 1 ]] || fail 'Lancer depuis un terminal interactif (ssh -t si nécessaire) pour sudo et le premier administrateur.'
if ((${#packages[@]})); then
    if (( EUID != 0 )); then command -v sudo >/dev/null || fail 'Des paquets manquent. Utiliser root ou installer sudo.'; fi
    "${as_root[@]}" apt-get -o DPkg::Lock::Timeout=90 update
    missing=()
    for package in "${packages[@]}"; do has_candidate "$package" || missing+=("$package"); done
    if ((${#missing[@]})) && [[ $engine == docker.io ]]; then
        printf 'Activation du composant Ubuntu universe pour les paquets Docker.\n'
        if ! command -v add-apt-repository >/dev/null; then "${as_root[@]}" apt-get -o DPkg::Lock::Timeout=90 install --no-remove -y software-properties-common; fi
        "${as_root[@]}" add-apt-repository -y -n universe
        "${as_root[@]}" apt-get -o DPkg::Lock::Timeout=90 update
    fi
    for package in "${packages[@]}"; do has_candidate "$package" || fail "Paquet $package absent des dépôts APT configurés. Vérifier les dépôts de cette version d’Ubuntu et de la famille Docker installée."; done
    "${as_root[@]}" apt-get -o DPkg::Lock::Timeout=90 install -y --no-install-recommends --no-remove "${packages[@]}"
fi
if (( refresh_snap )); then "${as_root[@]}" snap refresh docker; fi
has_compose || fail 'Le module Docker Compose v2 ou ultérieur est requis.'
docker buildx version >/dev/null || fail 'Buildx reste indisponible.'
export AV_DOCKER_SUDO=0
if ! docker info >/dev/null 2>&1; then
    # Un service local existant peut simplement nécessiter sudo pour lire son socket.
    if (( EUID != 0 )); then command -v sudo >/dev/null || fail 'Accès au moteur Docker refusé et sudo indisponible.'; fi
    if ! "${as_root[@]}" docker --host unix:///var/run/docker.sock info >/dev/null 2>&1; then
        if (( snap_engine )); then
            "${as_root[@]}" snap start docker
        else
            [[ -d /run/systemd/system ]] || fail 'Le moteur Docker est arrêté. Sur ce serveur sans systemd, le démarrer puis relancer.'
            "${as_root[@]}" systemctl enable --now docker.service
        fi
        "${as_root[@]}" docker --host unix:///var/run/docker.sock info >/dev/null || fail 'Docker ne répond pas. Consulter journalctl -u docker.'
    fi
    if ! docker info >/dev/null 2>&1; then export AV_DOCKER_SUDO=1; fi
fi
if ! is_project "$destination"; then
    git clone -- "$repo" "$destination" || fail "Échec du clonage. Vérifier l’accès de ce compte au dépôt privé. Avec une clé GitHub, relancer avec --ssh."
fi
cd -- "$destination"
bash demarrer.sh "${startup[@]}"
