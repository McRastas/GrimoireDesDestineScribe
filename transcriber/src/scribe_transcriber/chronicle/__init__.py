"""La chronique : des mots reconnus à la page publiée sur Discord.

- ``merge``        : parole de chaque joueur sur l'horloge commune, voix non transcrite ;
- ``segmentation`` : découpage en interventions de 5 à 15 secondes ;
- ``overlaps``     : moments où deux joueurs parlent vraiment en même temps ;
- ``timing``       : heures douteuses (durée nulle, mot placé hors de son enregistrement) ;
- ``quality``      : contrôle automatique (rien de perdu, rien en double, heures cohérentes) ;
- ``render``       : mise en page Markdown (tranches horaires, en-tête, contrôle) ;
- ``raw``          : transcription brute, tout ce que Whisper a produit ;
- ``publish``      : envoi sur Discord par webhook.

Le reste du programme importe depuis ``scribe_transcriber.chronicle`` (façade, voir
``storage/__init__.py`` pour le principe).
"""

from .merge import build_utterances, speech_by_speaker, unrecognized_speech
from .overlaps import MIN_OVERLAP, Overlap, find_overlaps
from .publish import Publisher, PublishError, WebhookPublisher
from .quality import QualityReport, check_quality
from .raw import raw_transcript
from .render import format_duration, render_markdown, render_summary, transcript_filename
from .segmentation import segment_interventions
from .timing import timing_doubts

__all__ = [
    "MIN_OVERLAP",
    "Overlap",
    "PublishError",
    "Publisher",
    "QualityReport",
    "WebhookPublisher",
    "build_utterances",
    "check_quality",
    "find_overlaps",
    "format_duration",
    "raw_transcript",
    "render_markdown",
    "render_summary",
    "segment_interventions",
    "speech_by_speaker",
    "timing_doubts",
    "transcript_filename",
    "unrecognized_speech",
]
