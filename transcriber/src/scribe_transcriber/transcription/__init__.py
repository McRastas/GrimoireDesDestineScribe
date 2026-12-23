"""De l'audio au texte : Whisper et tout ce qui l'entoure.

- ``prompt``  : texte d'amorce (phrase de départ et glossaire) ;
- ``whisper`` : le modèle lui-même, chargé au premier usage ;
- ``cleanup`` : nettoyage du texte brut (hésitations, phrases inventées, répétitions) ;
- ``runner``  : transcription de toute une session, lot par lot.

Le reste du programme importe depuis ``scribe_transcriber.transcription`` (façade, voir
``storage/__init__.py`` pour le principe).
"""

from .cleanup import clean_text
from .prompt import PROMPT_MAX_TOKENS, GlossaryReport, build_initial_prompt
from .runner import TranscriptionFailedError, transcribe_segments
from .whisper import ModelLoadError, Transcriber, WhisperTranscriber, short_name

__all__ = [
    "PROMPT_MAX_TOKENS",
    "GlossaryReport",
    "ModelLoadError",
    "Transcriber",
    "TranscriptionFailedError",
    "WhisperTranscriber",
    "build_initial_prompt",
    "clean_text",
    "short_name",
    "transcribe_segments",
]
