"""Assemblage des prises de parole de chaque joueur en une conversation chronologique."""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import timedelta

from ..models import AudioSegment, SessionInfo, TimedText, Utterance


def build_utterances(
    session: SessionInfo,
    transcribed: Iterable[tuple[AudioSegment, Sequence[TimedText]]],
) -> list[Utterance]:
    """Convertit les décalages relatifs de chaque segment en heures absolues, puis trie."""
    utterances = [
        Utterance(
            speaker_id=segment.speaker_id,
            speaker_name=session.speaker_name(segment.speaker_id),
            start=segment.started_at + timedelta(seconds=piece.start),
            end=segment.started_at + timedelta(seconds=piece.end),
            text=piece.text,
        )
        for segment, pieces in transcribed
        for piece in pieces
    ]
    utterances.sort(key=lambda utterance: utterance.start)
    return utterances


def merge_consecutive(utterances: Sequence[Utterance], max_gap: timedelta) -> list[Utterance]:
    """Regroupe les répliques qui se suivent d'une même personne, séparées de moins de ``max_gap``.

    Une phrase coupée par une respiration redevient une seule réplique, ce qui rend
    la lecture bien plus naturelle.
    """
    merged: list[Utterance] = []
    for utterance in utterances:
        previous = merged[-1] if merged else None
        if (
            previous is not None
            and previous.speaker_id == utterance.speaker_id
            and utterance.start - previous.end <= max_gap
        ):
            merged[-1] = replace(
                previous,
                end=max(previous.end, utterance.end),
                text=f"{previous.text} {utterance.text}",
            )
        else:
            merged.append(utterance)
    return merged
