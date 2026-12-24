#!/usr/bin/env bash
# Refait le récit d'une session sans relancer Whisper, sans rien publier (scribe-relecture).
#
#   scripts/relecture.sh <session>                                   réglages du .env
#   scripts/relecture.sh -e SCRIBE_NARRATION_MODEL=gemma-3-4b <session> un autre modèle
#   scripts/relecture.sh <session> --brut data/essais/<…>.brut.json   une transcription précise
#
# Le récit est écrit dans data/essais/<session>_<modèle Whisper>.recit-<modèle>.md.
# Quelques minutes de modèle de langage, au lieu des heures de Whisper : de quoi régler
# data/campagne.md ou comparer des modèles. Un seul calcul à la fois (même verrou que le
# passage de nuit), mais aucun conteneur n'est arrêté : Whisper ne tourne pas.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=scripts/commun.sh
source scripts/commun.sh

# Réglages changés le temps de la relecture : « -e VARIABLE=valeur », avant le nom
settings=()
while [[ ${1:-} == -e ]]; do
    if [[ ${2:-} != *=* ]]; then
        log "-e attend VARIABLE=valeur, par exemple -e SCRIBE_NARRATION_MODEL=gemma-3-4b"
        exit 2
    fi
    settings+=(-e "$2")
    shift 2
done

if [[ $# -eq 0 ]]; then
    log "Indique la session, par exemple : scripts/relecture.sh 2026-12-21_17-07-38_1241702818893660221"
    exit 2
fi

if ! take_lock; then
    log "Le passage de nuit ou un essai est en cours : réessaie quand il sera fini."
    exit 1
fi

docker compose run --rm "${settings[@]}" --entrypoint scribe-relecture transcriber "$@"
