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
    archives_root,
    audio_user_dirs,
    sessions_root,
)
from .sessions import load_session, transcript_path, update_session_file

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
    update_session_file(session.directory, changes)
    return load_session(session.directory)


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
