"""Détection d'activité vocale : les moments où quelqu'un parle vraiment.

Chaque joueur a sa propre piste (Discord envoie un flux par personne) : la voix détectée
sur sa piste est la sienne, sans mélange avec les autres. Ces moments servent à calculer
les vrais chevauchements (deux voix en même temps, silences exclus) et à repérer de la
voix que Whisper n'a pas transcrite.

Le détecteur est celui de faster-whisper (Silero), déjà installé avec Whisper. Les tests
utilisent un faux détecteur, sans modèle : c'est le rôle du protocole ``ActivityDetector``.
"""

from typing import Protocol

import numpy as np

from .loading import SAMPLE_RATE

# Réglés pour délimiter la voix au plus près (pas pour Whisper, qui a ses propres réglages) :
# - 250 ms de silence suffisent à séparer deux moments de parole ;
# - 30 ms de marge autour de la voix : assez pour ne pas rogner les consonnes, trop peu
#   pour créer de faux chevauchements quand deux joueurs s'enchaînent ;
# - un bruit de moins de 100 ms (clic, toux brève) n'est pas de la parole.
_MIN_SILENCE_MS = 250
_SPEECH_PAD_MS = 30
_MIN_SPEECH_MS = 100


class ActivityDetector(Protocol):
    """Ce que le reste du programme attend d'un détecteur de voix."""

    def detect(self, samples: np.ndarray) -> list[tuple[float, float]]:
        """Moments de parole (début, fin), en secondes depuis le début de ``samples``."""
        ...


class SileroActivityDetector:
    """Détecteur Silero de faster-whisper. Le modèle (2 Mo) est chargé au premier usage."""

    def __init__(self, *, threshold: float = 0.5) -> None:
        # Au-dessus de ce seuil (0 à 1), un morceau de 32 ms est considéré comme de la voix
        self._threshold = threshold

    def detect(self, samples: np.ndarray) -> list[tuple[float, float]]:
        # Import tardif : faster-whisper est lourd, et inutile si aucune session n'attend
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        options = VadOptions(
            threshold=self._threshold,
            min_silence_duration_ms=_MIN_SILENCE_MS,
            speech_pad_ms=_SPEECH_PAD_MS,
            min_speech_duration_ms=_MIN_SPEECH_MS,
        )
        return [
            (chunk["start"] / SAMPLE_RATE, chunk["end"] / SAMPLE_RATE)
            for chunk in get_speech_timestamps(samples, options)
        ]
