"""Préparation de l'audio avant Whisper.

- ``loading``  : lecture des fichiers, au format commun (float32, mono, 16 kHz) ;
- ``loudness`` : mise à niveau du volume de chaque joueur ;
- ``batching`` : regroupement des prises de parole en lots, pour transcrire plus vite.

Le reste du programme importe depuis ``scribe_transcriber.audio`` (façade, voir
``storage/__init__.py`` pour le principe).
"""

from .batching import Batch, Placement, build_batches
from .loading import SAMPLE_RATE, AudioLoader, load_audio
from .loudness import TARGET_DBFS, LevelingLoader

__all__ = [
    "SAMPLE_RATE",
    "TARGET_DBFS",
    "AudioLoader",
    "Batch",
    "LevelingLoader",
    "Placement",
    "build_batches",
    "load_audio",
]
