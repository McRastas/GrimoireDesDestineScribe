"""Conserver des sessions dans ``enregistrements/``, pour refaire des essais plus tard.

Seul l'audio des joueurs qui ont accepté qu'on le garde est copié (voir la demande
d'accord dans le README). La commande ``scribe-archive`` s'en sert pour conserver une
session après coup ; le passage de nuit, pour les parties lancées avec ``conserver:True``.
"""

import shutil
from collections.abc import Callable
from pathlib import Path

from ..models import SessionInfo
from .layout import AUDIO_DIRNAME, PUBLISHED_MARKER, archives_root, has_audio
from .sessions import purge_audio


class ArchiveError(RuntimeError):
    """La session ne peut pas être conservée (pas d'audio, ou déjà conservée)."""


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
