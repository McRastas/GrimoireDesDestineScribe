"""Lecture et écriture des dossiers de session.

Le format est partagé avec l'enregistreur Node.js (``recorder/src/storage.js``) :
toute modification doit être faite des deux côtés (voir README, « Contrat de données »).

    <data_dir>/sessions/<session_id>/
        audio/<user_id>/<début en millisecondes>.ogg
        session.json        écrit par l'enregistreur : la session est terminée
        transcript.md       écrit par le transcripteur
        .published          la chronique a été publiée sur Discord
"""

import json
import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path

from .models import AudioSegment, SessionInfo

logger = logging.getLogger(__name__)

SESSIONS_DIRNAME = "sessions"
AUDIO_DIRNAME = "audio"
SESSION_FILE = "session.json"
TRANSCRIPT_FILE = "transcript.md"
PUBLISHED_MARKER = ".published"
SUPPORTED_SCHEMA_VERSION = 1


class SessionFormatError(ValueError):
    """``session.json`` absent, illisible ou dans une version non prise en charge."""


def sessions_root(data_dir: Path) -> Path:
    return data_dir / SESSIONS_DIRNAME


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
        )
    except KeyError as exc:
        raise SessionFormatError(f"{path} : champ obligatoire manquant {exc}") from exc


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
