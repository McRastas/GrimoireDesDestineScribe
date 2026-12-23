#!/usr/bin/env bash
# Essai sur une session enregistrée : la retranscrit sans rien publier (commande scribe-essai).
#
#   scripts/essai.sh --list                                    sessions qui ont leur audio
#   scripts/essai.sh <session> [-v]                            réglages habituels (.env)
#   scripts/essai.sh -e SCRIBE_WHISPER_MODEL=small <session>   un réglage changé pour l'essai
#
# La chronique d'essai est écrite dans data/essais/<session>_<modèle>.md.
#
# Comme le passage de nuit : un seul calcul à la fois (même verrou), et les conteneurs de
# SCRIBE_PAUSE_CONTAINERS sont arrêtés pendant l'essai, puis relancés même en cas d'échec.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=scripts/commun.sh
source scripts/commun.sh

# Réglages changés le temps de l'essai : « -e VARIABLE=valeur », avant le nom de la session
settings=()
while [[ ${1:-} == -e ]]; do
    if [[ ${2:-} != *=* ]]; then
        log "-e attend VARIABLE=valeur, par exemple -e SCRIBE_WHISPER_MODEL=small"
        exit 2
    fi
    settings+=(-e "$2")
    shift 2
done

# Lister ne lance aucun calcul : ni verrou, ni conteneur arrêté
if [[ $# -eq 0 || $1 == --list ]]; then
    docker compose run --rm --entrypoint scribe-essai transcriber "$@"
    exit
fi

if ! take_lock; then
    log "Le passage de nuit ou un autre essai est en cours : réessaie quand il sera fini."
    exit 1
fi

pause_containers

docker compose run --rm "${settings[@]}" --entrypoint scribe-essai transcriber "$@"
