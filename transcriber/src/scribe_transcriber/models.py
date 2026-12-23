"""Structures de données du transcripteur.

Des dataclasses figées (``frozen=True``) : une fois créée, une valeur ne change plus,
ce qui évite les modifications accidentelles quand elle passe de fonction en fonction.
``slots=True`` réduit la mémoire et interdit d'ajouter un attribut par erreur de frappe.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SessionInfo:
    """Métadonnées d'une session, lues depuis ``session.json`` (écrit par l'enregistreur)."""

    session_id: str
    directory: Path
    guild_id: str
    channel_id: str
    channel_name: str
    started_at: datetime
    ended_at: datetime
    end_reason: str
    participants: dict[str, str]
    # Demandé au lancement de l'écoute (/ecoute-debut conserver:True) : après publication,
    # l'audio va dans enregistrements/ au lieu d'être supprimé
    keep_audio: bool = False
    # Personnes présentes mais pas enregistrées : refus, ou pas de réponse à la demande d'accord
    not_recorded: int = 0
    # Joueurs qui ont accepté qu'on garde leur audio. None pour les sessions enregistrées avant
    # la demande d'accord : tout leur audio peut alors être conservé
    keep_audio_users: frozenset[str] | None = None

    @property
    def duration(self) -> timedelta:
        return self.ended_at - self.started_at

    def speaker_name(self, user_id: str) -> str:
        """Pseudo du participant, ou son identifiant si le pseudo est inconnu."""
        return self.participants.get(user_id, user_id)


@dataclass(frozen=True, slots=True)
class AudioSegment:
    """Un fichier audio : une prise de parole d'une seule personne."""

    speaker_id: str
    path: Path
    started_at: datetime


@dataclass(frozen=True, slots=True)
class TimedText:
    """Texte reconnu dans un segment, avec ses décalages en secondes depuis le début du segment."""

    start: float
    end: float
    text: str


@dataclass(frozen=True, slots=True)
class Utterance:
    """Une réplique datée et attribuée à un participant."""

    speaker_id: str
    speaker_name: str
    start: datetime
    end: datetime
    text: str
