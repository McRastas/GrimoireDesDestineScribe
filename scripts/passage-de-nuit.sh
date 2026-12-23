#!/usr/bin/env bash
# Passage de nuit du Scribe, à lancer par cron :
#   1. ne fait rien s'il n'y a aucune session à transcrire ;
#   2. arrête les conteneurs listés dans SCRIBE_PAUSE_CONTAINERS (.env) pour libérer
#      la mémoire (sur une Raspberry Pi à 4 Go, Whisper et Minecraft ne tiennent pas ensemble) ;
#   3. transcrit et publie ;
#   4. relance ces conteneurs, même si la transcription a échoué.
#
# Un seul calcul à la fois : réglé pour la qualité, un passage peut durer plus de 10 heures,
# et le cron suivant (ou un essai lancé à la main) ne doit pas en démarrer un second.
#
# Les arguments sont transmis au transcripteur (par exemple --dry-run).
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=scripts/commun.sh
source scripts/commun.sh

if ! take_lock; then
    log "Un passage ou un essai est déjà en cours : rien à faire."
    exit 0
fi

pending=0
for session in "$data_dir"/sessions/*/; do
    [[ -f "$session/session.json" && ! -e "$session/.published" ]] && pending=$((pending + 1))
done
if ((pending == 0)); then
    log "Aucune session en attente : rien à faire."
    exit 0
fi
log "$pending session(s) en attente."

pause_containers

# Hors ligne : les modèles sont déjà sur le disque. Aucune dépendance à Hugging Face ni au
# réseau pendant la nuit (le banc d'essai et les téléchargements manuels restent en ligne).
docker compose run --rm -e HF_HUB_OFFLINE=1 transcriber "$@"
