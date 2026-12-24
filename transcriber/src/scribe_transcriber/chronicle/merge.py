"""Assemblage de la parole de chaque joueur sur l'horloge commune du Scribe.

Chaque enregistrement porte dans son nom l'heure de son début, prise sur l'horloge du
Scribe au moment où l'audio arrive de Discord : toutes les pistes partagent donc la même
référence. L'heure d'un mot = début de son enregistrement + sa position dans celui-ci.

1. ``build_utterances`` : chaque phrase reconnue, datée mot par mot ;
2. ``unrecognized_speech`` : la voix détectée que Whisper n'a pas transcrite, gardée à sa
   place pour ne rien perdre de la chronologie ;
3. ``speech_by_speaker`` : les moments où chaque joueur parle vraiment, pour les
   chevauchements (voir overlaps.py).
Le découpage en interventions vient ensuite (voir segmentation.py).
"""

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta

from ..models import AudioSegment, SessionInfo, SpokenWord, TimedText, Utterance

# Moment de parole : (début, fin) en secondes depuis le début de l'enregistrement
Speech = Sequence[tuple[float, float]]

# Voix sans aucun texte : en dessous de cette durée, c'est un bruit (toux, rire bref)
# plutôt qu'une parole manquée
MIN_SILENT_SEGMENT_SECONDS = 0.5
# Voix non couverte par les mots reconnus, dans un enregistrement qui a du texte : on ne
# la signale qu'à partir d'une seconde (les bornes des mots de Whisper sont approximatives)
MIN_UNCOVERED_SECONDS = 1.0
# Marge autour de chaque mot reconnu : la voix qui la touche est considérée comme transcrite
_WORD_MARGIN = 0.3
# Deux morceaux de voix non transcrite plus proches que ça n'en forment qu'un
_UNCOVERED_JOIN = 0.5


def _at(segment: AudioSegment, seconds: float) -> datetime:
    return segment.started_at + timedelta(seconds=seconds)


def build_utterances(
    session: SessionInfo,
    transcribed: Iterable[tuple[AudioSegment, Sequence[TimedText]]],
) -> list[Utterance]:
    """Convertit les décalages relatifs de chaque segment en heures absolues, puis trie.

    Une phrase sans le détail des mots devient un seul « mot » qui la couvre entière :
    toute la suite (découpage, contrôle) peut ainsi raisonner sur des mots.
    """
    utterances: list[Utterance] = []
    for segment, pieces in transcribed:
        for piece in pieces:
            if piece.words:
                words = tuple(
                    SpokenWord(
                        _at(segment, w.start), _at(segment, w.end), w.text, outside=w.outside
                    )
                    for w in piece.words
                )
            else:
                start, end = _at(segment, piece.start), _at(segment, piece.end)
                words = (SpokenWord(start, end, f" {piece.text}", exact=False),)
            utterances.append(
                Utterance(
                    speaker_id=segment.speaker_id,
                    speaker_name=session.speaker_name(segment.speaker_id),
                    start=_at(segment, piece.start),
                    end=_at(segment, piece.end),
                    text=piece.text,
                    words=words,
                    invented=piece.invented,
                    notes=piece.notes,
                )
            )
    utterances.sort(key=lambda utterance: (utterance.start, utterance.end))
    return utterances


def unrecognized_speech(
    session: SessionInfo,
    speech: Mapping[AudioSegment, Speech],
    transcribed: Iterable[tuple[AudioSegment, Sequence[TimedText]]],
) -> list[Utterance]:
    """Voix détectée que Whisper n'a pas transcrite, en interventions sans texte.

    Un enregistrement sans aucun texte reconnu : toute sa voix, d'un bloc. Un enregistrement
    avec du texte : les morceaux de voix d'au moins une seconde qu'aucun mot ne couvre.
    Une phrase inventée par Whisper ne compte pas comme texte : la voix qu'elle recouvre
    est bien de la voix non transcrite.
    """
    covered: dict[AudioSegment, list[tuple[float, float]]] = {}
    for segment, pieces in transcribed:
        for piece in pieces:
            if piece.invented:
                continue
            spans = [(w.start, w.end) for w in piece.words] or [(piece.start, piece.end)]
            covered.setdefault(segment, []).extend(spans)

    result: list[Utterance] = []
    for segment, regions in speech.items():
        if not regions:
            continue
        if segment not in covered:
            if sum(end - start for start, end in regions) >= MIN_SILENT_SEGMENT_SECONDS:
                result.append(_unrecognized(session, segment, regions[0][0], regions[-1][1]))
            continue
        for start, end in _uncovered(regions, covered[segment]):
            if end - start >= MIN_UNCOVERED_SECONDS:
                result.append(_unrecognized(session, segment, start, end))
    return result


def _uncovered(regions: Speech, spans: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Parties de ``regions`` qu'aucun mot (élargi de sa marge) ne touche, recollées
    quand elles sont proches."""
    blocked = sorted((start - _WORD_MARGIN, end + _WORD_MARGIN) for start, end in spans)
    pieces: list[tuple[float, float]] = []
    for start, end in regions:
        cursor = start
        for low, high in blocked:
            if high <= cursor or low >= end:
                continue
            if low > cursor:
                pieces.append((cursor, low))
            cursor = max(cursor, high)
            if cursor >= end:
                break
        if cursor < end:
            pieces.append((cursor, end))
    joined: list[tuple[float, float]] = []
    for start, end in pieces:
        if joined and start - joined[-1][1] < _UNCOVERED_JOIN:
            joined[-1] = (joined[-1][0], end)
        else:
            joined.append((start, end))
    return joined


def _unrecognized(
    session: SessionInfo, segment: AudioSegment, start: float, end: float
) -> Utterance:
    return Utterance(
        speaker_id=segment.speaker_id,
        speaker_name=session.speaker_name(segment.speaker_id),
        start=_at(segment, start),
        end=_at(segment, end),
        text="",
        unrecognized=True,
    )


def speech_by_speaker(
    speech: Mapping[AudioSegment, Speech],
) -> dict[str, list[tuple[datetime, datetime]]]:
    """Moments de parole de chaque joueur, à l'heure de l'horloge commune, triés."""
    result: dict[str, list[tuple[datetime, datetime]]] = {}
    for segment, regions in speech.items():
        result.setdefault(segment.speaker_id, []).extend(
            (_at(segment, start), _at(segment, end)) for start, end in regions
        )
    for regions in result.values():
        regions.sort()
    return result
