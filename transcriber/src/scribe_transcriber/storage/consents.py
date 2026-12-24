"""Derniers choix des joueurs, lus dans ``<data_dir>/accords.json``, et leur application.

C'est l'enregistreur qui écrit ce fichier, quand un joueur répond à la demande d'accord
(voir ``recorder/src/consent/registry.js``). Le transcripteur le relit au moment de traiter
une session : **le dernier choix l'emporte**, même s'il a changé depuis la partie. Un joueur
qui se rétracte le soir même n'apparaît donc pas dans la chronique de la nuit.

Un joueur absent du fichier n'a jamais répondu : l'enregistreur ne l'a pas enregistré,
il n'y a rien à retirer. On ne le compte donc ni parmi les refus, ni parmi les accords.
"""

import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from ..models import SessionInfo
from .layout import (
    CONSENT_FILE,
    PUBLISHED_MARKER,
    RAW_TRANSCRIPT_FILE,
    STORY_FILE,
    TRANSCRIPT_FILE,
    archives_root,
    audio_user_dirs,
    sessions_root,
    trials_root,
)
from .sessions import (
    load_session,
    publication_path,
    raw_transcript_path,
    story_path,
    transcript_path,
    update_session_file,
)

logger = logging.getLogger(__name__)


# Version d'accords.json comprise ici ; l'enregistreur écrit la même
SUPPORTED_SCHEMA_VERSION = 1


class ConsentFormatError(ValueError):
    """``accords.json`` est illisible : sans lui, impossible de savoir qui s'est rétracté,
    donc aucune session n'est traitée tant qu'il n'est pas réparé."""


@dataclass(frozen=True, slots=True)
class Consents:
    """Ce que le transcripteur doit savoir des choix des joueurs."""

    refused: frozenset[str] = frozenset()
    """Joueurs qui refusent d'être enregistrés (refus, ou accord retiré depuis)."""

    no_keep: frozenset[str] = frozenset()
    """Joueurs qui ne veulent pas qu'on garde leur audio (les refus en font partie)."""

    def __post_init__(self) -> None:
        # Refuser l'enregistrement, c'est aussi refuser qu'on garde son audio : la règle est
        # imposée ici, une fois pour toutes, quelle que soit la façon de créer l'objet.
        # La classe est figée (frozen) : object.__setattr__ est le moyen prévu pour cela.
        object.__setattr__(self, "no_keep", self.no_keep | self.refused)


def load_consents(data_dir: Path) -> Consents:
    """Lit les choix des joueurs. Sans fichier (personne n'a encore répondu), aucune
    contrainte : les sessions sont traitées comme elles ont été enregistrées."""
    path = data_dir / CONSENT_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Consents()
    except (OSError, json.JSONDecodeError) as exc:
        raise ConsentFormatError(f"Impossible de lire {path} : {exc}") from exc

    if not isinstance(raw, dict) or raw.get("schema_version") != SUPPORTED_SCHEMA_VERSION:
        version = raw.get("schema_version") if isinstance(raw, dict) else None
        raise ConsentFormatError(
            f"{path} : version de format {version!r} non prise en charge "
            f"(attendue : {SUPPORTED_SCHEMA_VERSION})"
        )
    users = raw.get("users", {})
    if not isinstance(users, dict) or not all(isinstance(c, dict) for c in users.values()):
        raise ConsentFormatError(f"{path} : « users » doit associer chaque joueur à son choix")

    # « is True » plutôt qu'un simple test de vérité : seul un vrai booléen vaut accord
    refused = frozenset(user for user, choice in users.items() if choice.get("record") is not True)
    keeping = frozenset(user for user, choice in users.items() if choice.get("keep_audio") is True)
    return Consents(refused=refused, no_keep=frozenset(users) - keeping)


def apply_latest_choices(session: SessionInfo, consents: Consents) -> SessionInfo:
    """Met une session pas encore publiée en accord avec les derniers choix des joueurs.

    - Un joueur qui s'est rétracté depuis la partie est retiré : son audio est supprimé,
      il compte parmi les non-enregistrés, et la transcription et le récit déjà écrits
      (qui contiennent sa voix) sont supprimés, pour être refaits sans lui. Une
      publication commencée repart de zéro : les messages déjà publiés restent.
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
    if withdrawn:
        # Tout ce qui contient sa voix est refait sans lui
        for derived in (
            transcript_path(session),
            raw_transcript_path(session),
            story_path(session),
            publication_path(session),
        ):
            derived.unlink(missing_ok=True)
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
    update_session_file(session.directory, changes)
    return load_session(session.directory)


def purge_refused_audio(data_dir: Path, consents: Consents) -> list[Path]:
    """Supprime ce qui reste de la voix des joueurs qui refusent désormais d'être
    enregistrés : leur audio dans les enregistrements conservés et les sessions publiées
    dont l'audio est resté en place, et les transcriptions (brute et mise en page), récits
    et chroniques d'essai qui contiennent leurs paroles (la transcription n'est plus
    publiée quand le récit l'est). Les sessions en attente sont traitées à part, par
    ``apply_latest_choices`` ; ce qui est déjà publié sur Discord ne change pas.

    Renvoie les dossiers et fichiers supprimés.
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
        raw = directory / RAW_TRANSCRIPT_FILE
        if _mentions(raw, consents.refused):
            # Avec elle, ce qui en est tiré : transcription, récit, et récits d'essai
            trials = trials_root(data_dir).glob(f"{directory.name}_*.recit-*.md")
            for path in (raw, directory / TRANSCRIPT_FILE, directory / STORY_FILE, *trials):
                if path.exists():
                    path.unlink()
                    removed.append(path)
    for raw in sorted(trials_root(data_dir).glob("*.brut.json")):
        if _mentions(raw, consents.refused):
            # La chronique et les récits d'essai qui vont avec : même début de nom
            base = raw.name.removesuffix(".brut.json")
            related = [raw.with_name(f"{base}.md"), *raw.parent.glob(f"{base}.recit-*.md")]
            for path in (raw, *related):
                if path.exists():
                    path.unlink()
                    removed.append(path)
    return removed


def _mentions(raw_file: Path, users: frozenset[str]) -> bool:
    """La transcription brute contient-elle la voix de l'un de ces joueurs ?
    Un fichier illisible est gardé : on ne supprime que ce dont on est sûr."""
    try:
        content = json.loads(raw_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    segments = content.get("segments", []) if isinstance(content, dict) else []
    return any(isinstance(entry, dict) and entry.get("speaker_id") in users for entry in segments)
