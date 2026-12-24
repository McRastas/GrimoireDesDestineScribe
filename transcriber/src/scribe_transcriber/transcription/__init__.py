"""De l'audio au texte : Whisper et tout ce qui l'entoure.

- ``prompt``  : texte d'amorce (phrase de départ et glossaire) ;
- ``whisper`` : le modèle lui-même, chargé au premier usage ;
- ``cleanup`` : repérage de ce que Whisper invente (sous-titres, boucles, mots collés) ;
- ``runner``  : transcription de toute une session, lot par lot.

Le reste du programme importe depuis ``scribe_transcriber.transcription`` (façade, voir
``storage/__init__.py`` pour le principe).
"""

from .cleanup import (
    collapse_repeated_words,
    collapse_text_loops,
    is_hallucination,
    split_glued,
)
from .prompt import PROMPT_MAX_TOKENS, GlossaryReport, build_initial_prompt
from .runner import Transcription, TranscriptionFailedError, clean_raw_pieces, transcribe_segments
from .whisper import ModelLoadError, Transcriber, WhisperTranscriber, short_name

__all__ = [
    "PROMPT_MAX_TOKENS",
    "GlossaryReport",
    "ModelLoadError",
    "Transcriber",
    "Transcription",
    "TranscriptionFailedError",
    "WhisperTranscriber",
    "build_initial_prompt",
    "clean_raw_pieces",
    "collapse_repeated_words",
    "collapse_text_loops",
    "is_hallucination",
    "short_name",
    "split_glued",
    "transcribe_segments",
]
