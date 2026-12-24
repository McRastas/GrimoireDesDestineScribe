"""Découpage de la parole de chaque joueur en interventions de 5 à 15 secondes.

Une intervention trop longue (une minute de description du meneur) noie les échanges ;
trop courte, elle hache les phrases. Les règles, de la plus forte à la plus faible :

1. on coupe toujours entre deux mots, jamais au milieu d'un mot : un fragment de Whisper
   fait corps avec le mot qu'il complète (« l » + « 'aventure », « peut » + « -être »,
   « viens » + « ? », voir text.py) ;
2. un autre joueur prend la parole pendant une pause : nouvelle intervention, pour garder
   l'ordre réel des échanges (question, réponse, reprise) ;
3. mais s'il parle par-dessus, sans pause, la phrase n'est pas coupée : c'est un
   chevauchement, signalé à part (voir overlaps.py) ;
4. une pause plus longue que ``max_pause`` (SCRIBE_MERGE_GAP_SECONDS) sépare toujours ;
5. à partir de 5 secondes, on coupe à la première fin de phrase ; à partir de 15 secondes,
   à la première virgule ou pause d'au moins 300 ms ; au-delà de 30 secondes sans rien de
   tout cela, à la première micro-pause.

Les phrases inventées par Whisper et la voix non transcrite restent des interventions à
part : elles ne se mêlent jamais aux vraies paroles.
"""

import bisect
import re
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from itertools import groupby

from ..models import SpokenWord, Utterance
from ..text import attaches_to_previous, join_words, opens

MIN_SECONDS = 5.0
MAX_SECONDS = 15.0
HARD_MAX_SECONDS = 30.0
# Pause assez longue pour couper une intervention déjà longue
SOFT_PAUSE_SECONDS = 0.3
# Dernier recours, au-delà de HARD_MAX_SECONDS
MICRO_PAUSE_SECONDS = 0.15
# En dessous de cet écart entre deux mots, un autre joueur qui commence parle « en même
# temps » : l'imprécision des horodatages ne permet pas d'y voir une prise de parole
MIN_TURN_GAP_SECONDS = 0.2

# Fin de phrase : ponctuation finale, éventuellement suivie d'un guillemet ou d'une
# parenthèse, espace comprise à la française (« dit. »)
_SENTENCE_END = re.compile(r"[.!?…](?:\s*[»\"')\]])*\s*$")
_CLAUSE_END = re.compile(r"[,;:—–](?:\s*[»\"')\]])*\s*$")


def segment_interventions(
    utterances: Sequence[Utterance], *, max_pause: timedelta
) -> list[Utterance]:
    """Interventions de tous les joueurs, triées par heure de début.

    ``utterances`` : phrases reconnues (avec leurs mots), phrases inventées et voix non
    transcrite, dans n'importe quel ordre.
    """
    apart = [u for u in utterances if u.invented or u.unrecognized]
    spoken = [u for u in utterances if not (u.invented or u.unrecognized)]

    # Débuts de parole de tout le monde (mots, et voix non transcrite : c'est aussi de la
    # voix) : pour savoir si un autre joueur a pris la parole pendant une pause
    starts = sorted(
        [(word.start, u.speaker_id) for u in spoken for word in u.words]
        + [(u.start, u.speaker_id) for u in utterances if u.unrecognized]
    )
    start_times = [moment for moment, _ in starts]

    def someone_else_starts(speaker_id: str, after: datetime, before: datetime) -> bool:
        low = bisect.bisect_right(start_times, after)
        high = bisect.bisect_left(start_times, before)
        return any(starts[i][1] != speaker_id for i in range(low, high))

    interventions = list(apart)
    by_speaker = sorted(spoken, key=lambda u: (u.speaker_id, u.start))
    for speaker_id, speaker_utterances in groupby(by_speaker, key=lambda u: u.speaker_id):
        units = list(_units(list(speaker_utterances)))
        current: list[_Unit] = []
        for unit in units:
            if current and _split_before(current, unit, max_pause, someone_else_starts):
                interventions.append(_intervention(speaker_id, current))
                current = []
            current.append(unit)
        if current:
            interventions.append(_intervention(speaker_id, current))

    interventions.sort(key=lambda u: (u.start, u.end))
    return interventions


class _Unit:
    """Un mot et les fragments qui le complètent (« l » + « 'aventure ») : rien ne les
    sépare. Avec ce qu'il faut savoir pour décider d'une coupure."""

    __slots__ = ("notes", "source", "words")

    def __init__(self, words: list[SpokenWord], source: Utterance, notes: tuple[str, ...]) -> None:
        self.words = words
        self.source = source  # la phrase de Whisper d'où viennent les mots
        self.notes = notes  # notes de cette phrase, portées par sa première unité

    @property
    def start(self) -> datetime:
        return self.words[0].start

    @property
    def end(self) -> datetime:
        return max(word.end for word in self.words)

    @property
    def text(self) -> str:
        return join_words(word.text for word in self.words)


def _units(utterances: list[Utterance]) -> list[_Unit]:
    """Tous les mots du joueur, groupés en unités insécables, dans l'ordre.

    Dans une même phrase de Whisper, un fragment (« 'aventure », « -être », « ? ») rejoint
    le mot qui le précède, une ponctuation ouvrante (« « ») celui qui la suit.
    Les notes d'une phrase suivent sa première unité.
    """
    units: list[_Unit] = []
    for utterance in utterances:
        # Par sécurité, une phrase sans mots compte pour un seul « mot » : rien ne se perd
        words = utterance.words or (
            SpokenWord(utterance.start, utterance.end, f" {utterance.text}", exact=False),
        )
        for index, group in enumerate(_groups(words)):
            units.append(_Unit(group, utterance, utterance.notes if index == 0 else ()))
    units.sort(key=lambda unit: unit.start)
    return units


def _groups(words: Sequence[SpokenWord]) -> list[list[SpokenWord]]:
    """Les mots d'une phrase, groupés : chaque groupe est un mot et ses fragments."""
    groups: list[list[SpokenWord]] = []
    opening: list[SpokenWord] = []  # ponctuation ouvrante, en attente du mot suivant
    for word in words:
        if opens(word.text):
            opening.append(word)
        elif opening:
            groups.append([*opening, word])
            opening = []
        elif groups and attaches_to_previous(word.text):
            groups[-1].append(word)
        else:
            groups.append([word])
    if opening:  # ponctuation ouvrante en fin de phrase : avec le mot précédent
        if groups:
            groups[-1] += opening
        else:
            groups.append(opening)
    return groups


# Quelqu'un d'autre que ce joueur commence-t-il à parler entre ces deux instants ?
_TurnCheck = Callable[[str, datetime, datetime], bool]


def _split_before(
    current: list[_Unit], unit: _Unit, max_pause: timedelta, someone_else_starts: _TurnCheck
) -> bool:
    """Faut-il commencer une nouvelle intervention avant ``unit`` ?"""
    previous = current[-1]
    gap = (unit.start - previous.end).total_seconds()
    duration = (previous.end - current[0].start).total_seconds()

    if gap > max_pause.total_seconds():
        return True
    if gap >= MIN_TURN_GAP_SECONDS and someone_else_starts(
        unit.source.speaker_id, previous.end, unit.start
    ):
        return True
    if duration >= MIN_SECONDS and _SENTENCE_END.search(previous.text):
        return True
    if duration >= MAX_SECONDS and (_CLAUSE_END.search(previous.text) or gap >= SOFT_PAUSE_SECONDS):
        return True
    return duration >= HARD_MAX_SECONDS and gap >= MICRO_PAUSE_SECONDS


def _intervention(speaker_id: str, units: list[_Unit]) -> Utterance:
    words = tuple(word for unit in units for word in unit.words)
    # Notes dans l'ordre, sans doublon
    notes = tuple(dict.fromkeys(note for unit in units for note in unit.notes))
    return Utterance(
        speaker_id=speaker_id,
        speaker_name=units[0].source.speaker_name,
        start=words[0].start,
        end=max(word.end for word in words),
        text=join_words(word.text for word in words),
        words=words,
        notes=notes,
    )
