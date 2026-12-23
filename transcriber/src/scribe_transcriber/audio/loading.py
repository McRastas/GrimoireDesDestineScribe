"""Lecture des fichiers audio, dans le format commun à tout le programme.

Tous les tableaux audio du projet sont en float32, mono, à 16 kHz : c'est ce qu'attend
Whisper. Les autres modules reçoivent une fonction de lecture (``AudioLoader``) plutôt
que d'appeler ``load_audio`` eux-mêmes : les tests leur passent un faux son, sans fichier.
"""

from collections.abc import Callable
from pathlib import Path

import numpy as np

# Whisper travaille en 16 kHz mono : tous les tableaux audio du projet sont à ce format
SAMPLE_RATE = 16_000


# Une fonction qui lit un fichier et renvoie son audio : load_audio, ou un faux dans les tests
AudioLoader = Callable[[Path], np.ndarray]


def load_audio(path: Path) -> np.ndarray:
    """Décode un fichier (Ogg, m4a, mp3…) en tableau float32 mono à 16 kHz."""
    from faster_whisper import decode_audio

    return decode_audio(str(path), sampling_rate=SAMPLE_RATE)
