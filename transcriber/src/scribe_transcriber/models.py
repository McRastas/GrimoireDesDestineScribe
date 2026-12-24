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
class Word:
    """Un mot reconnu par Whisper, avec ses décalages en secondes (même origine que la phrase).

    ``outside`` : Whisper plaçait ce mot hors de sa prise de parole, dans le silence ajouté
    entre deux enregistrements d'un lot. Ses temps ont été ramenés au bord de la prise de
    parole : ils sont approximatifs, et la chronique le signale.
    """

    start: float
    end: float
    text: str
    # Confiance de Whisper dans ce mot, de 0 à 1
    probability: float = 1.0
    outside: bool = False


@dataclass(frozen=True, slots=True)
class TimedText:
    """Texte reconnu dans un segment, avec ses décalages en secondes depuis le début du segment.

    ``words`` détaille la phrase mot par mot, quand Whisper le fournit : c'est ce qui permet
    de rattacher chaque mot à son vrai enregistrement et de couper aux bons endroits.
    ``invented`` : phrase que Whisper a très probablement inventée (sous-titres « entendus »
    dans le silence) ; elle est signalée dans la chronique, jamais mêlée aux vraies paroles.
    ``notes`` : remarques à afficher avec le texte (une boucle de Whisper réduite, par exemple).
    """

    start: float
    end: float
    text: str
    words: tuple[Word, ...] = ()
    invented: bool = False
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SpokenWord:
    """Un mot daté sur l'horloge commune du Scribe.

    ``exact`` est faux pour une phrase entière que Whisper a rendue sans le détail des
    mots : elle tient lieu d'un seul « mot », dont seules les bornes sont connues.
    ``outside`` : heure approximative, voir ``Word``.
    """

    start: datetime
    end: datetime
    text: str
    exact: bool = True
    outside: bool = False


@dataclass(frozen=True, slots=True)
class Utterance:
    """Une intervention datée et attribuée à un participant.

    ``words`` : ses mots datés, s'ils sont connus. ``unrecognized`` : de la voix a été
    détectée à ce moment, mais Whisper n'en a tiré aucun texte (le texte est alors vide) ;
    l'intervention est gardée à sa place pour ne rien perdre de la chronologie.
    ``invented`` et ``notes`` : voir ``TimedText``.
    """

    speaker_id: str
    speaker_name: str
    start: datetime
    end: datetime
    text: str
    words: tuple[SpokenWord, ...] = ()
    unrecognized: bool = False
    invented: bool = False
    notes: tuple[str, ...] = ()
