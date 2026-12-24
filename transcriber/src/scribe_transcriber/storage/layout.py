"""Plan du dossier ``data/``, partagé avec l'enregistreur Node.js.

C'est le seul fichier qui connaît les noms des dossiers et des fichiers : le reste du
programme passe par ces constantes et ces fonctions. Le même plan est décrit côté
enregistreur dans ``recorder/src/recording/storage.js`` et dans le README (« Contrat de
données ») : toute modification se fait des deux côtés.

    <data_dir>/
        accords.json                choix des joueurs, écrit par l'enregistreur
        sessions/<session_id>/
            audio/<user_id>/<début en millisecondes>.ogg
            session.json            écrit par l'enregistreur : la session est terminée
            transcript.md           la transcription mise en page, écrite par le transcripteur
            transcription-brute.json
                                    tout ce que Whisper a produit, sans traitement
            recit.md                le récit écrit par le modèle de langage local (publié
                                    à la place de transcript.md quand le récit est activé)
            publication.json        avancement d'une publication en plusieurs messages
            .published              la chronique a été publiée sur Discord
        essais/<session_id>_<modèle>.md, …_<modèle>.brut.json, …_<modèle>.recit-<llm>.md
            chroniques et récits d'essai (scribe-essai, scribe-relecture) : jamais publiés
        enregistrements/<session_id>/
            enregistrements conservés (même contenu, sans .published) : jamais traités,
            utilisables par le banc d'essai ; seul l'audio d'un joueur qui refuse ensuite
            d'être enregistré en est retiré (voir consents.purge_refused_audio)
"""

from pathlib import Path

# Sous-dossiers de data/
SESSIONS_DIRNAME = "sessions"  # sessions terminées, en attente ou déjà publiées
ARCHIVES_DIRNAME = "enregistrements"  # sessions conservées pour le banc d'essai
TRIALS_DIRNAME = "essais"  # chroniques d'essai, jamais publiées
AUDIO_DIRNAME = "audio"  # dans une session : un sous-dossier par joueur

# Fichiers
CONSENT_FILE = "accords.json"  # à la racine de data/
SESSION_FILE = "session.json"  # sa présence signifie que la session est terminée
TRANSCRIPT_FILE = "transcript.md"
RAW_TRANSCRIPT_FILE = "transcription-brute.json"  # jamais publiée
STORY_FILE = "recit.md"  # le récit du modèle de langage local
PUBLICATION_FILE = "publication.json"  # avancement d'une publication en plusieurs messages
PUBLISHED_MARKER = ".published"  # la chronique est publiée (contient la date)


def sessions_root(data_dir: Path) -> Path:
    """Dossier des sessions à traiter (et de celles déjà publiées)."""
    return data_dir / SESSIONS_DIRNAME


def archives_root(data_dir: Path) -> Path:
    """Dossier des enregistrements conservés."""
    return data_dir / ARCHIVES_DIRNAME


def trials_root(data_dir: Path) -> Path:
    """Dossier des chroniques d'essai (commande ``scribe-essai``)."""
    return data_dir / TRIALS_DIRNAME


def find_session_dir(data_dir: Path, name: str) -> Path | None:
    """Dossier d'une session, en cours de traitement ou conservée ; None si introuvable.

    Une session conservée après publication existe aux deux endroits : dans ``sessions/``
    sans son audio, dans ``enregistrements/`` avec. On préfère celle qui a l'audio.
    """
    candidates = [
        root / name
        for root in (sessions_root(data_dir), archives_root(data_dir))
        if (root / name / SESSION_FILE).is_file()
    ]
    with_audio = [candidate for candidate in candidates if has_audio(candidate)]
    return (with_audio or candidates or [None])[0]


def audio_sessions(data_dir: Path) -> dict[str, Path]:
    """Sessions qui ont encore leur audio, en attente ou conservées : nom -> dossier.

    Si une session a de l'audio aux deux endroits, c'est le dossier de ``sessions/`` qui
    est donné, comme ``find_session_dir``.
    """
    found: dict[str, Path] = {}
    for root in (sessions_root(data_dir), archives_root(data_dir)):
        if not root.is_dir():
            continue
        for directory in sorted(root.iterdir()):
            if (directory / SESSION_FILE).is_file() and has_audio(directory):
                found.setdefault(directory.name, directory)
    return dict(sorted(found.items()))


def has_audio(directory: Path) -> bool:
    """La session contient-elle encore au moins un fichier audio ?"""
    return any(directory.glob(f"{AUDIO_DIRNAME}/*/*.ogg"))


def audio_user_dirs(directory: Path) -> dict[str, Path]:
    """Dossier audio de chaque joueur d'une session : identifiant -> dossier."""
    audio = directory / AUDIO_DIRNAME
    if not audio.is_dir():
        return {}
    return {child.name: child for child in sorted(audio.iterdir()) if child.is_dir()}
