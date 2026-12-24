"""La chronique : des mots reconnus à la page publiée sur Discord.

- ``merge``        : parole de chaque joueur sur l'horloge commune, voix non transcrite ;
- ``segmentation`` : découpage en interventions de 5 à 15 secondes ;
- ``overlaps``     : moments où deux joueurs parlent vraiment en même temps ;
- ``timing``       : heures douteuses (durée nulle, mot placé hors de son enregistrement) ;
- ``quality``      : contrôle automatique (rien de perdu, rien en double, heures cohérentes) ;
- ``render``       : mise en page Markdown (tranches horaires, en-tête, contrôle) ;
- ``raw``          : transcription brute, tout ce que Whisper a produit ;
- ``publish``      : envoi sur Discord par webhook, en un message ou dans un fil.

Le reste du programme importe depuis ``scribe_transcriber.chronicle`` (façade, voir
``storage/__init__.py`` pour le principe).
"""

from .merge import build_utterances, speech_by_speaker, unrecognized_speech
from .overlaps import MIN_OVERLAP, Overlap, find_overlaps
from .publish import (
    DiscordError,
    Publication,
    Publisher,
    PublishError,
    WebhookPublisher,
    split_messages,
)
from .quality import QualityReport, check_quality
from .raw import RAW_FORMAT, raw_transcript
from .render import (
    escape_markdown,
    format_duration,
    render_markdown,
    render_summary,
    thread_title,
    transcript_filename,
)
from .segmentation import segment_interventions
from .timing import timing_doubts

__all__ = [
    "MIN_OVERLAP",
    "RAW_FORMAT",
    "DiscordError",
    "Overlap",
    "Publication",
    "PublishError",
    "Publisher",
    "QualityReport",
    "WebhookPublisher",
    "build_utterances",
    "check_quality",
    "escape_markdown",
    "find_overlaps",
    "format_duration",
    "raw_transcript",
    "render_markdown",
    "render_summary",
    "segment_interventions",
    "speech_by_speaker",
    "split_messages",
    "thread_title",
    "timing_doubts",
    "transcript_filename",
    "unrecognized_speech",
]
