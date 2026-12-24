"""Le récit : la chronique réécrite par un modèle de langage local.

À partir des interventions de la transcription, un modèle de langage qui tourne sur le
réseau local (LM Studio, Ollama, llama.cpp) écrit le récit de la partie : ce qui arrive
dans le jeu, scène par scène, avec un résumé, ce qu'il faut retenir et le hors-jeu utile.
Le hors-jeu personnel est laissé de côté. C'est ce récit qui est publié.

- ``client``   : dialogue avec le serveur du modèle, qui doit rester sur le réseau local ;
- ``blocks``   : découpage en passages qui tiennent dans la fenêtre du modèle ;
- ``prompts``  : les consignes données au modèle ;
- ``parsing``  : lecture de ses réponses ;
- ``checks``   : répliques introuvables écartées, noms à vérifier ;
- ``writer``   : enchaînement, passage par passage, puis résumé ;
- ``document`` : mise en page Markdown.
"""

from .client import LanguageModel, LocalModel, NarrationError, ensure_local, is_local_address
from .document import control_line, render_story
from .writer import Scene, Story, write_story

__all__ = [
    "LanguageModel",
    "LocalModel",
    "NarrationError",
    "Scene",
    "Story",
    "control_line",
    "ensure_local",
    "is_local_address",
    "render_story",
    "write_story",
]
