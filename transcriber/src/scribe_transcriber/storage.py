"""Lecture et écriture des dossiers de session.

Le format est partagé avec l'enregistreur Node.js (``recorder/src/storage.js``) :
toute modification doit être faite des deux côtés (voir README, « Contrat de données »).

    <data_dir>/sessions/<session_id>/
        audio/<user_id>/<début en millisecondes>.ogg
        session.json        écrit par l'enregistreur : la session est terminée
        transcript.md       écrit par le transcripteur
        .published          la chronique a été publiée sur Discord

    <data_dir>/enregistrements/<session_id>/
        enregistrements conservés (même contenu, sans .published) : jamais traités,
        utilisables par le banc d'essai ; seul l'audio d'un joueur qui refuse ensuite
        d'être enregistré en est retiré (voir purge_refused_audio)

    <data_dir>/accords.json
        choix des joueurs, écrit par l'enregistreur (voir consents.py)
"""

import json
import logging
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .consents import Consents
from .models import AudioSegment, SessionInfo

logger = logging.getLogger(__name__)

SESSIONS_DIRNAME = "sessions"
ARCHIVES_DIRNAME = "enregistrements"
AUDIO_DIRNAME = "audio"
SESSION_FILE = "session.json"
TRANSCRIPT_FILE = "transcript.md"
PUBLISHED_MARKER = ".published"
SUPPORTED_SCHEMA_VERSION = 1


class SessionFormatError(ValueError):
    """``session.json`` absent, illisible ou dans une version non prise en charge."""


class ArchiveError(RuntimeError):
    """La session ne peut pas être conservée (pas d'audio, ou déjà conservée)."""


def sessions_root(data_dir: Path) -> Path:
    return data_dir / SESSIONS_DIRNAME


def archives_root(data_dir: Path) -> Path:
    return data_dir / ARCHIVES_DIRNAME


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


def has_audio(directory: Path) -> bool:
    return any(directory.glob(f"{AUDIO_DIRNAME}/*/*.ogg"))


def find_pending_sessions(data_dir: Path) -> list[Path]:
    """Sessions terminées (``session.json`` présent) et pas encore publiées, de la plus ancienne
    à la plus récente (les noms de dossier commencent par la date)."""
    root = sessions_root(data_dir)
    if not root.is_dir():
        return []
    return sorted(
        directory
        for directory in root.iterdir()
        if directory.is_dir()
        and (directory / SESSION_FILE).is_file()
        and not (directory / PUBLISHED_MARKER).exists()
    )


def load_session(directory: Path) -> SessionInfo:
    path = directory / SESSION_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SessionFormatError(f"Impossible de lire {path} : {exc}") from exc

    version = raw.get("schema_version")
    if version != SUPPORTED_SCHEMA_VERSION:
        raise SessionFormatError(
            f"{path} : version de format {version!r} non prise en charge "
            f"(attendue : {SUPPORTED_SCHEMA_VERSION})"
        )

    try:
        return SessionInfo(
            session_id=raw["session_id"],
            directory=directory,
            guild_id=raw["guild_id"],
            channel_id=raw["channel_id"],
            channel_name=raw["channel_name"],
            # Python 3.11+ comprend le « Z » final produit par toISOString() en JavaScript
            started_at=datetime.fromisoformat(raw["started_at"]),
            ended_at=datetime.fromisoformat(raw["ended_at"]),
            end_reason=raw["end_reason"],
            participants=dict(raw.get("participants", {})),
            # Champ facultatif : absent des sessions enregistrées avant son ajout
            keep_audio=bool(raw.get("keep_audio", False)),
            # Champs facultatifs ajoutés avec la demande d'accord
            not_recorded=_count(raw.get("not_recorded", 0), path),
            keep_audio_users=_user_ids(raw.get("keep_audio_users"), path),
        )
    except KeyError as exc:
        raise SessionFormatError(f"{path} : champ obligatoire manquant {exc}") from exc


def _count(value: object, path: Path) -> int:
    # bool est un int en Python : True ne doit pas passer pour 1
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise SessionFormatError(f"{path} : not_recorded doit être un entier positif ou nul")
    return value


def _user_ids(value: object, path: Path) -> frozenset[str] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise SessionFormatError(f"{path} : keep_audio_users doit être une liste d'identifiants")
    return frozenset(value)


def list_segments(session: SessionInfo) -> list[AudioSegment]:
    """Tous les segments audio de la session, triés par heure de début."""
    segments: list[AudioSegment] = []
    for path in (session.directory / AUDIO_DIRNAME).glob("*/*.ogg"):
        try:
            started_ms = int(path.stem)
        except ValueError:
            logger.warning("Fichier ignoré (nom inattendu) : %s", path)
            continue
        segments.append(
            AudioSegment(
                speaker_id=path.parent.name,
                path=path,
                started_at=datetime.fromtimestamp(started_ms / 1000, tz=UTC),
            )
        )
    return sorted(segments, key=lambda segment: segment.started_at)


def transcript_path(session: SessionInfo) -> Path:
    return session.directory / TRANSCRIPT_FILE


def write_transcript(session: SessionInfo, markdown: str) -> Path:
    """Écriture atomique : on écrit un fichier temporaire puis on le renomme."""
    target = transcript_path(session)
    tmp = target.with_suffix(".md.tmp")
    tmp.write_text(markdown, encoding="utf-8")
    tmp.replace(target)
    return target


def mark_published(session: SessionInfo) -> None:
    (session.directory / PUBLISHED_MARKER).write_text(
        datetime.now(UTC).isoformat() + "\n", encoding="utf-8"
    )


def purge_audio(session: SessionInfo) -> None:
    """Supprime les fichiers audio (données personnelles) une fois la chronique publiée."""
    shutil.rmtree(session.directory / AUDIO_DIRNAME, ignore_errors=True)


def audio_user_dirs(directory: Path) -> dict[str, Path]:
    """Dossier audio de chaque joueur d'une session : identifiant -> dossier."""
    audio = directory / AUDIO_DIRNAME
    if not audio.is_dir():
        return {}
    return {child.name: child for child in sorted(audio.iterdir()) if child.is_dir()}


def apply_latest_choices(session: SessionInfo, consents: Consents) -> SessionInfo:
    """Met une session pas encore publiée en accord avec les derniers choix des joueurs.

    - Un joueur qui s'est rétracté depuis la partie est retiré : son audio est supprimé,
      il compte parmi les non-enregistrés, et une transcription déjà écrite (qui contient
      sa voix) est supprimée, pour être refaite sans lui.
    - Un joueur qui ne veut plus qu'on garde son audio est retiré de ``keep_audio_users``.

    ``session.json`` est réécrit : ces changements tiennent, même si le joueur change encore
    d'avis plus tard. Renvoie la session inchangée (le même objet) si rien ne bouge.
    """
    audio_dirs = audio_user_dirs(session.directory)
    withdrawn = sorted((set(session.participants) | set(audio_dirs)) & consents.refused)
    keep = session.keep_audio_users
    if keep is not None:
        keep = keep - consents.no_keep
    if not withdrawn and keep == session.keep_audio_users:
        return session

    for user in withdrawn:
        if user in audio_dirs:
            shutil.rmtree(audio_dirs[user])
    transcript = transcript_path(session)
    if withdrawn and transcript.exists():
        transcript.unlink()
    if withdrawn:
        # Le nombre seulement : même dans les journaux, on ne dit pas qui a refusé
        logger.info(
            "Session %s : %d joueur(s) retiré(s), qui se sont rétractés depuis la partie",
            session.session_id,
            len(withdrawn),
        )

    changes: dict[str, object] = {
        "participants": {
            user: name for user, name in session.participants.items() if user not in withdrawn
        },
        "not_recorded": session.not_recorded + len(withdrawn),
    }
    if keep is not None:
        changes["keep_audio_users"] = sorted(keep)
    _update_session_file(session.directory, changes)
    return load_session(session.directory)


def _update_session_file(directory: Path, changes: dict[str, object]) -> None:
    """Modifie quelques champs de ``session.json`` en gardant tous les autres, même ceux
    qu'on ne connaît pas (ajoutés par une version plus récente de l'enregistreur)."""
    path = directory / SESSION_FILE
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.update(changes)
    tmp = path.with_name(f"{SESSION_FILE}.tmp")
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)  # atomique, comme à l'écriture par l'enregistreur


def purge_refused_audio(data_dir: Path, consents: Consents) -> list[Path]:
    """Supprime l'audio gardé des joueurs qui refusent désormais d'être enregistrés :
    enregistrements conservés, et sessions publiées dont l'audio est resté en place.
    Les sessions en attente sont traitées à part, par ``apply_latest_choices``.

    Renvoie les dossiers supprimés.
    """
    if not consents.refused:
        return []
    published = [
        directory
        for directory in sessions_root(data_dir).glob("*")
        if (directory / PUBLISHED_MARKER).exists()
    ]
    archived = [directory for directory in archives_root(data_dir).glob("*") if directory.is_dir()]
    removed: list[Path] = []
    for directory in sorted(published + archived):
        for user, user_dir in audio_user_dirs(directory).items():
            if user in consents.refused:
                shutil.rmtree(user_dir)
                removed.append(user_dir)
    return removed


def audio_users_to_keep(session: SessionInfo) -> list[str]:
    """Joueurs dont l'audio peut être conservé : ceux qui l'ont accepté (tous, pour une
    session d'avant la demande d'accord) et qui ont bien de l'audio dans la session."""
    files = session.directory.glob(f"{AUDIO_DIRNAME}/*/*.ogg")
    users = sorted({path.parent.name for path in files})
    if session.keep_audio_users is None:
        return users
    return [user for user in users if user in session.keep_audio_users]


def archive_session(session: SessionInfo, data_dir: Path, *, move_audio: bool) -> Path:
    """Copie la session (audio, session.json, transcription) dans ``enregistrements/``.

    Seul l'audio des joueurs qui ont accepté qu'on le garde est copié.
    ``move_audio=True`` : l'audio est ensuite retiré de ``sessions/`` (après publication).
    La copie est faite d'abord dans un dossier temporaire puis renommée : une copie
    interrompue (disque plein, coupure) ne laisse jamais d'enregistrement à moitié copié.
    """
    if not has_audio(session.directory):
        raise ArchiveError(f"La session {session.session_id} n'a plus d'audio : rien à conserver")
    kept_users = audio_users_to_keep(session)
    if not kept_users:
        raise ArchiveError(
            f"Session {session.session_id} : aucun joueur n'a accepté qu'on garde son audio"
        )
    target = archives_root(data_dir) / session.session_id
    if target.exists():
        raise ArchiveError(f"La session {session.session_id} est déjà conservée : {target}")

    tmp = target.with_name(f".{target.name}.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(session.directory, tmp, ignore=_archive_filter(session.directory, kept_users))
    tmp.rename(target)
    if move_audio:
        purge_audio(session)
    return target


def _archive_filter(directory: Path, kept_users: list[str]) -> Callable[[str, list[str]], set[str]]:
    """Pour ``shutil.copytree`` : ni le marqueur de publication, ni les fichiers temporaires,
    ni l'audio des joueurs qui n'ont pas accepté qu'on le garde."""
    audio_dir = directory / AUDIO_DIRNAME

    def ignore(current: str, names: list[str]) -> set[str]:
        skipped = {name for name in names if name == PUBLISHED_MARKER or name.endswith(".tmp")}
        if Path(current) == audio_dir:
            skipped |= {name for name in names if name not in kept_users}
        return skipped

    return ignore
