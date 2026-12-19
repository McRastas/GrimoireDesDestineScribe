"""Conserver des sessions dans ``enregistrements/``, ou lister celles qui y sont.

    python -m scribe_transcriber.archive <session> [<session> …]   copie (l'original reste)
    python -m scribe_transcriber.archive --list                      liste les conservées

Une session conservée n'est jamais traitée ni supprimée automatiquement. Elle sert à
refaire des essais (banc d'essai, nouveaux modèles) sur de vraies parties.
"""

import argparse
import logging
from collections.abc import Sequence
from pathlib import Path

from .config import ConfigError, Settings
from .render import format_duration
from .storage import (
    SESSION_FILE,
    ArchiveError,
    SessionFormatError,
    archive_session,
    archives_root,
    has_audio,
    load_session,
    sessions_root,
)

logger = logging.getLogger("scribe_transcriber.archive")


def _size_mb(directory: Path) -> float:
    return sum(f.stat().st_size for f in directory.rglob("*") if f.is_file()) / 1_000_000


def sessions_with_audio(data_dir: Path) -> list[str]:
    """Sessions de ``sessions/`` qui ont encore leur audio : celles qu'on peut conserver."""
    root = sessions_root(data_dir)
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if (p / SESSION_FILE).is_file() and has_audio(p))


def list_archives(data_dir: Path) -> list[str]:
    """Une ligne par session conservée : nom, date, durée, participants, taille."""
    root = archives_root(data_dir)
    if not root.is_dir():
        return []
    lines = []
    for directory in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        try:
            session = load_session(directory)
        except SessionFormatError:
            lines.append(f"{directory.name}  (session.json illisible)")
            continue
        names = ", ".join(session.participants.values()) or "aucun participant"
        lines.append(
            f"{directory.name}  {format_duration(session.duration)}  {names}  "
            f"{_size_mb(directory):.0f} Mo"
        )
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m scribe_transcriber.archive",
        description="Conserve des sessions dans enregistrements/ (copie), ou les liste.",
    )
    parser.add_argument("sessions", nargs="*", help="noms de dossiers dans sessions/")
    parser.add_argument("--list", action="store_true", help="lister les sessions conservées")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        logger.error("Configuration invalide : %s", exc)
        return 2

    if args.list or not args.sessions:
        lines = list_archives(settings.data_dir)
        print("\n".join(lines) if lines else "Aucune session conservée.")
        return 0

    failures = 0
    for name in args.sessions:
        if not name.strip():
            failures += 1
            logger.error("Nom de session vide : la variable $SESSION est-elle bien définie ?")
            continue
        directory = sessions_root(settings.data_dir) / name
        if not (directory / SESSION_FILE).is_file():
            failures += 1
            logger.error("%s : session introuvable dans sessions/", name)
            continue
        try:
            target = archive_session(load_session(directory), settings.data_dir, move_audio=False)
        except (ArchiveError, SessionFormatError) as exc:
            failures += 1
            logger.error("%s : %s", name, exc)
            continue
        logger.info("%s conservée dans %s (%.0f Mo)", name, target, _size_mb(target))

    if failures:
        available = sessions_with_audio(settings.data_dir)
        logger.info(
            "\nSessions qui ont encore leur audio :\n%s",
            "\n".join(f"  {name}" for name in available) or "  (aucune)",
        )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
