#!/usr/bin/env bash
# Passage de nuit du Scribe, à lancer par cron :
#   1. ne fait rien s'il n'y a aucune session à transcrire ;
#   2. arrête les conteneurs listés dans SCRIBE_PAUSE_CONTAINERS (.env) pour libérer
#      la mémoire (sur une Raspberry Pi à 4 Go, Whisper et Minecraft ne tiennent pas ensemble) ;
#   3. transcrit et publie ;
#   4. relance ces conteneurs, même si la transcription a échoué.
#
# Un seul passage à la fois : réglé pour la qualité, un passage peut durer plus de 10 heures,
# et le cron suivant (ou un lancement à la main) ne doit pas en démarrer un second.
#
# Les arguments sont transmis au transcripteur (par exemple --dry-run).
set -euo pipefail

cd "$(dirname "$0")/.."

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

# Lecture d'une variable du .env sans l'exécuter (plus sûr que « source .env »)
env_value() {
    local line
    line=$(grep -E "^$1=" .env 2>/dev/null | tail -n 1 || true)
    printf '%s' "${line#*=}"
}

data_dir=$(env_value SCRIBE_DATA_PATH)
data_dir=${data_dir:-./data}
pause_containers=$(env_value SCRIBE_PAUSE_CONTAINERS)

# Verrou tenu jusqu'à la fin du script (descripteur 9), libéré automatiquement par le
# système même si le script est tué : jamais de verrou orphelin à supprimer à la main
exec 9>"$data_dir/.passage-de-nuit.lock"
if ! flock --nonblock 9; then
    log "Un passage est déjà en cours : rien à faire."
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

stopped=()
restart_paused() {
    local container
    for container in "${stopped[@]}"; do
        if docker start "$container" >/dev/null; then
            log "Relancé : $container"
        else
            log "ÉCHEC de la relance de $container : à relancer à la main (docker start $container)"
        fi
    done
}
# Exécuté dans tous les cas à la sortie : succès, échec ou interruption
trap restart_paused EXIT

for container in $pause_containers; do
    if [[ $(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null) == "true" ]]; then
        docker stop "$container" >/dev/null
        stopped+=("$container")
        log "Arrêté pour libérer la mémoire : $container"
    fi
done

# Hors ligne : les modèles sont déjà sur le disque. Aucune dépendance à Hugging Face ni au
# réseau pendant la nuit (le banc d'essai et les téléchargements manuels restent en ligne).
docker compose run --rm -e HF_HUB_OFFLINE=1 transcriber "$@"
