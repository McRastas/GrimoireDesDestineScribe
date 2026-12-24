"""Lire et écrire une session : ``session.json``, fichiers audio, chronique.

Une session est un dossier de ``sessions/`` (voir ``layout``). L'enregistreur l'écrit
pendant la partie ; le transcripteur la lit la nuit, y dépose la chronique
(``transcript.md``), puis la marque comme publiée et supprime l'audio.
"""

import json
import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..models import AudioSegment, SessionInfo
from .layout import (
    AUDIO_DIRNAME,
    PUBLICATION_FILE,
    PUBLISHED_MARKER,
    RAW_TRANSCRIPT_FILE,
    SESSION_FILE,
    STORY_FILE,
    TRANSCRIPT_FILE,
    sessions_root,
)

logger = logging.getLogger(__name__)

# Version de session.json comprise ici ; l'enregistreur écrit la même (README : « Contrat
# de données »)
SUPPORTED_SCHEMA_VERSION = 1


class SessionFormatError(ValueError):
    """``session.json`` absent, illisible ou dans une version non prise en charge."""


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
    return write_text_atomic(transcript_path(session), markdown)


def raw_transcript_path(session: SessionInfo) -> Path:
    return session.directory / RAW_TRANSCRIPT_FILE


def story_path(session: SessionInfo) -> Path:
    """Le récit (narration/), publié à la place de la transcription quand il est activé."""
    return session.directory / STORY_FILE


def publication_path(session: SessionInfo) -> Path:
    """Avancement de la publication : une publication coupée reprend où elle s'était arrêtée."""
    return session.directory / PUBLICATION_FILE


def write_raw_transcript(session: SessionInfo, content: dict[str, Any]) -> Path:
    """Transcription brute à côté de la chronique (voir chronicle/raw.py)."""
    return write_json_atomic(raw_transcript_path(session), content)


def write_text_atomic(target: Path, text: str) -> Path:
    """Un arrêt brutal ne laisse jamais un fichier à moitié écrit : on écrit un fichier
    temporaire, puis on le renomme (opération atomique sur le même disque)."""
    tmp = target.with_name(f"{target.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(target)
    return target


def write_json_atomic(target: Path, content: dict[str, Any]) -> Path:
    return write_text_atomic(target, json.dumps(content, ensure_ascii=False, indent=1) + "\n")


def mark_published(session: SessionInfo) -> None:
    (session.directory / PUBLISHED_MARKER).write_text(
        datetime.now(UTC).isoformat() + "\n", encoding="utf-8"
    )


def purge_audio(session: SessionInfo) -> None:
    """Supprime les fichiers audio (données personnelles) une fois la chronique publiée."""
    shutil.rmtree(session.directory / AUDIO_DIRNAME, ignore_errors=True)


def update_session_file(directory: Path, changes: dict[str, object]) -> None:
    """Modifie quelques champs de ``session.json`` en gardant tous les autres, même ceux
    qu'on ne connaît pas (ajoutés par une version plus récente de l'enregistreur)."""
    path = directory / SESSION_FILE
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw.update(changes)
    tmp = path.with_name(f"{SESSION_FILE}.tmp")
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)  # atomique, comme à l'écriture par l'enregistreur
