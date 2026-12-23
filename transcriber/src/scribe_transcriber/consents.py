"""Derniers choix des joueurs, lus dans ``<data_dir>/accords.json``.

C'est l'enregistreur qui écrit ce fichier, quand un joueur répond à la demande d'accord
(voir ``recorder/src/consent.js``). Le transcripteur le relit au moment de traiter une
session : **le dernier choix l'emporte**, même s'il a changé depuis la partie. Un joueur
qui se rétracte le soir même n'apparaît donc pas dans la chronique de la nuit.

Un joueur absent du fichier n'a jamais répondu : l'enregistreur ne l'a pas enregistré,
il n'y a rien à retirer. On ne le compte donc ni parmi les refus, ni parmi les accords.
"""

import json
from dataclasses import dataclass
from pathlib import Path

CONSENT_FILE = "accords.json"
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
