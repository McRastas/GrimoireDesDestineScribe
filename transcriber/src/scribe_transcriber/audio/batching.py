"""Regroupement des prises de parole en lots pour Whisper.

Pourquoi : Whisper traite toujours des fenêtres de 30 secondes. Un fichier de 1 seconde
est complété par du silence et coûte autant que 30 secondes de parole (environ 15 s de
calcul sur une Raspberry Pi 5 avec le modèle medium). Une partie compte des milliers de
prises de parole courtes : les transcrire une par une prendrait des heures.

Solution : on colle bout à bout les prises de parole d'un même joueur, séparées par un
court silence, pour remplir les fenêtres. On transcrit le lot d'un coup, puis chaque
phrase est rattachée à la prise de parole d'où elle vient grâce à sa position dans le lot.
"""

import bisect
import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby

import numpy as np

from ..models import AudioSegment
from .loading import SAMPLE_RATE, AudioLoader

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Placement:
    """Position d'une prise de parole dans le lot, en secondes."""

    segment: AudioSegment
    offset: float
    duration: float


@dataclass(frozen=True, slots=True)
class Batch:
    speaker_id: str
    samples: np.ndarray
    placements: tuple[Placement, ...]

    @property
    def duration(self) -> float:
        return len(self.samples) / SAMPLE_RATE

    def locate(self, position: float) -> Placement:
        """Prise de parole qui contient ``position`` (secondes depuis le début du lot).

        Une position tombée dans le silence ajouté entre deux prises de parole est
        rattachée à la plus proche (à la précédente en cas d'égalité) : Whisper étire
        parfois le dernier mot d'une prise de parole dans ce silence, ou fait commencer
        trop tôt le premier mot de la suivante.
        """
        offsets = [placement.offset for placement in self.placements]
        index = max(bisect.bisect_right(offsets, position) - 1, 0)
        current = self.placements[index]
        if index + 1 < len(self.placements):
            end = current.offset + current.duration
            following = self.placements[index + 1]
            if position > end and following.offset - position < position - end:
                return following
        return current


def build_batches(
    segments: Sequence[AudioSegment],
    load_audio: AudioLoader,
    *,
    max_seconds: float = 300.0,
    gap_seconds: float = 1.0,
) -> Iterator[Batch]:
    """Lots d'au plus ``max_seconds`` secondes, un seul joueur par lot.

    La taille maximale limite la mémoire utilisée (5 minutes en 16 kHz ≈ 19 Mo).
    Un fichier illisible est journalisé et ignoré. Les lots sont produits un par un
    (générateur) : un seul est en mémoire à la fois.
    """
    gap = np.zeros(int(gap_seconds * SAMPLE_RATE), dtype=np.float32)
    by_speaker = sorted(segments, key=lambda s: (s.speaker_id, s.started_at))

    for speaker_id, speaker_segments in groupby(by_speaker, key=lambda s: s.speaker_id):
        chunks: list[np.ndarray] = []
        placements: list[Placement] = []
        position = 0.0

        for segment in speaker_segments:
            try:
                audio = load_audio(segment.path)
            except Exception:
                logger.exception("Fichier audio illisible, ignoré : %s", segment.path)
                continue
            duration = len(audio) / SAMPLE_RATE

            if placements and position + duration > max_seconds:
                yield Batch(speaker_id, np.concatenate(chunks), tuple(placements))
                chunks, placements, position = [], [], 0.0

            placements.append(Placement(segment, offset=position, duration=duration))
            chunks += [audio.astype(np.float32, copy=False), gap]
            position += duration + gap_seconds

        if placements:
            yield Batch(speaker_id, np.concatenate(chunks), tuple(placements))
