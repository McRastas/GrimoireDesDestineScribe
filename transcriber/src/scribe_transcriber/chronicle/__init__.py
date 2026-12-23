"""La chronique : des phrases reconnues à la page publiée sur Discord.

- ``merge``   : répliques de tous les joueurs, remises dans l'ordre de la conversation ;
- ``render``  : mise en page Markdown (tranches horaires, paroles simultanées, en-tête) ;
- ``publish`` : envoi sur Discord par webhook.

Le reste du programme importe depuis ``scribe_transcriber.chronicle`` (façade, voir
``storage/__init__.py`` pour le principe).
"""

from .merge import build_utterances, merge_consecutive
from .publish import Publisher, PublishError, WebhookPublisher
from .render import format_duration, render_markdown, render_summary, transcript_filename

__all__ = [
    "PublishError",
    "Publisher",
    "WebhookPublisher",
    "build_utterances",
    "format_duration",
    "merge_consecutive",
    "render_markdown",
    "render_summary",
    "transcript_filename",
]
