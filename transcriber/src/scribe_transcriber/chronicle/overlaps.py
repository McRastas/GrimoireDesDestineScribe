"""Chevauchements : les moments où deux joueurs parlent vraiment en même temps.

Une intervention n'est pas faite que de parole : elle contient des respirations et des
pauses. Comparer ses seules bornes surestime les chevauchements. On compare donc la voix
elle-même, d'après la meilleure source disponible pour chaque intervention :

1. la voix détectée sur la piste du joueur (``audio.activity``) : silences exclus ;
2. sinon, les mots reconnus par Whisper : les pauses entre les mots sont exclues ;
3. sinon, les bornes de l'intervention : le chevauchement n'est alors que « potentiel ».

Seule l'intervention qui commence pendant que l'autre parle déjà est marquée : c'est elle
qui coupe la parole. Moins de 300 ms de voix commune : ignoré, c'est l'imprécision normale.
"""

import bisect
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..models import Utterance

# En dessous, le chevauchement est insignifiant (et dans la marge d'erreur des horodatages)
MIN_OVERLAP = timedelta(milliseconds=300)

# Intervalle de temps, en secondes depuis l'origine des dates (calculs plus simples)
_Span = tuple[float, float]


@dataclass(frozen=True, slots=True)
class Overlap:
    """Une intervention commencée pendant que d'autres joueurs parlaient encore."""

    speakers: tuple[str, ...]
    """Joueurs qui parlaient déjà, dans l'ordre où ils avaient commencé."""

    duration: timedelta
    """Temps pendant lequel les voix se sont vraiment superposées."""

    certain: bool = True
    """``False`` : calculé sur les seules bornes des interventions, qui peuvent contenir
    des silences ; le chevauchement n'est que potentiel."""


def find_overlaps(
    interventions: Sequence[Utterance],
    speech: Mapping[str, Sequence[tuple[datetime, datetime]]] | None = None,
) -> list[Overlap | None]:
    """Pour chaque intervention : avec qui elle se chevauche, et combien de temps.

    ``speech`` : voix détectée de chaque joueur (voir merge.speech_by_speaker), ou ``None``.
    Suppose les interventions triées par heure de début. Les phrases inventées par Whisper
    ne comptent pas : ce n'est pas de la voix.
    """
    timeline = _SpeechTimeline(speech)
    voices = [timeline.voice(u) for u in interventions]
    overlaps: list[Overlap | None] = []
    # Interventions commencées plus tôt et pas encore finies : les seules à comparer
    ongoing: list[int] = []
    for index, intervention in enumerate(interventions):
        ongoing = [k for k in ongoing if interventions[k].end > intervention.start]
        if intervention.invented:  # pas de la voix : ni marquée, ni comparée
            overlaps.append(None)
            continue
        own, own_certain = voices[index]
        shared_by_speaker: dict[str, list[_Span]] = {}
        certain = own_certain
        for other_index in ongoing:
            other = interventions[other_index]
            if other.speaker_id == intervention.speaker_id:
                continue
            other_voice, other_certain = voices[other_index]
            shared = _intersect(own, other_voice)
            if shared:
                shared_by_speaker.setdefault(other.speaker_name, []).extend(shared)
                certain = certain and other_certain
        ongoing.append(index)
        speakers = [
            name
            for name, spans in shared_by_speaker.items()
            if _total(_union(spans)) >= MIN_OVERLAP.total_seconds()
        ]
        if not speakers:
            overlaps.append(None)
            continue
        together = _union([span for name in speakers for span in shared_by_speaker[name]])
        overlaps.append(Overlap(tuple(speakers), timedelta(seconds=_total(together)), certain))
    return overlaps


class _SpeechTimeline:
    """Voix détectée de chaque joueur, prête à être découpée par intervention."""

    def __init__(self, speech: Mapping[str, Sequence[tuple[datetime, datetime]]] | None) -> None:
        self._spans: dict[str, list[_Span]] = {
            speaker: sorted((start.timestamp(), end.timestamp()) for start, end in regions)
            for speaker, regions in (speech or {}).items()
        }
        self._starts = {speaker: [s for s, _ in spans] for speaker, spans in self._spans.items()}

    def voice(self, intervention: Utterance) -> tuple[list[_Span], bool]:
        """Moments de voix de l'intervention, et s'ils sont sûrs (voix ou mots) ou non."""
        low, high = intervention.start.timestamp(), intervention.end.timestamp()
        spans = self._spans.get(intervention.speaker_id)
        if spans:
            # Toutes les plages qui peuvent toucher [low, high] : celles qui commencent
            # avant high, en partant de la dernière commencée avant low
            first = max(bisect.bisect_right(self._starts[intervention.speaker_id], low) - 1, 0)
            last = bisect.bisect_left(self._starts[intervention.speaker_id], high)
            clipped = [
                (max(start, low), min(end, high))
                for start, end in spans[first:last]
                if end > low and start < high
            ]
            if clipped:
                return clipped, True
        if intervention.words and not intervention.unrecognized:
            words = _union([(w.start.timestamp(), w.end.timestamp()) for w in intervention.words])
            # Une phrase sans le détail des mots n'a que ses bornes : pas sûr
            return words, all(word.exact for word in intervention.words)
        return [(low, high)], False


def _union(spans: Sequence[_Span]) -> list[_Span]:
    merged: list[_Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _intersect(first: Sequence[_Span], second: Sequence[_Span]) -> list[_Span]:
    """Moments communs à deux listes de plages triées et sans recouvrement interne."""
    shared: list[_Span] = []
    i = j = 0
    while i < len(first) and j < len(second):
        start = max(first[i][0], second[j][0])
        end = min(first[i][1], second[j][1])
        if start < end:
            shared.append((start, end))
        if first[i][1] < second[j][1]:
            i += 1
        else:
            j += 1
    return shared


def _total(spans: Sequence[_Span]) -> float:
    return sum(end - start for start, end in spans)
