# shellcheck shell=bash
# Fonctions communes aux scripts du Scribe : à inclure avec « source », pas à lancer.
#
#   log MESSAGE        message daté, pour le journal
#   env_value NOM      valeur d'une variable du .env, sans exécuter le fichier
#   take_lock          un seul calcul à la fois (passage de nuit ou essai) : échoue si pris
#   pause_containers   arrête les conteneurs de SCRIBE_PAUSE_CONTAINERS, relancés à la sortie
#
# Les scripts qui l'incluent se placent d'abord à la racine du dépôt (là où est le .env).

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

# Lecture d'une variable du .env sans l'exécuter (plus sûr que « source .env »)
env_value() {
    local line
    line=$(grep -E "^$1=" .env 2>/dev/null | tail -n 1 || true)
    printf '%s' "${line#*=}"
}

data_dir=$(env_value SCRIBE_DATA_PATH)
data_dir=${data_dir:-./data}

# Verrou tenu jusqu'à la fin du script (descripteur 9), libéré automatiquement par le
# système même si le script est tué : jamais de verrou orphelin à supprimer à la main.
# Le passage de nuit et les essais partagent ce verrou : deux transcriptions en même
# temps ne tiendraient pas dans la mémoire d'une Raspberry Pi à 4 Go.
take_lock() {
    exec 9>"$data_dir/.passage-de-nuit.lock"
    flock --nonblock 9
}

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

# Libère la mémoire pour Whisper : sur une Raspberry Pi à 4 Go, Whisper et Minecraft ne
# tiennent pas ensemble. Les conteneurs arrêtés sont relancés à la sortie du script, dans
# tous les cas : succès, échec ou interruption (Ctrl+C).
pause_containers() {
    trap restart_paused EXIT
    local container
    for container in $(env_value SCRIBE_PAUSE_CONTAINERS); do
        if [[ $(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null) == "true" ]]; then
            docker stop "$container" >/dev/null
            stopped+=("$container")
            log "Arrêté pour libérer la mémoire : $container"
        fi
    done
}
