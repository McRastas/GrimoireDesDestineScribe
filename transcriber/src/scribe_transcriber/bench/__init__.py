"""Outils de mesure, pour choisir le meilleur modèle Whisper.

- ``metrics``   : comparaison de textes mot à mot (taux d'erreur, alignement) ;
- ``vote``      : vote entre les transcriptions de plusieurs modèles ;
- ``benchmark`` : banc d'essai, mesure du temps, de la mémoire et des erreurs.

Rien ici ne sert au passage de nuit : ce sont des outils d'essai, lancés à la main.
"""

from .benchmark import (
    BenchmarkResult,
    check_source,
    format_table,
    run_one_model,
    segments_for,
    short_name,
    vote_result,
)
from .metrics import align_words, normalize_words, word_error_rate
from .vote import vote

__all__ = [
    "BenchmarkResult",
    "align_words",
    "check_source",
    "format_table",
    "normalize_words",
    "run_one_model",
    "segments_for",
    "short_name",
    "vote",
    "vote_result",
    "word_error_rate",
]
