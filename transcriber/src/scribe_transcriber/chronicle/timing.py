"""Horodatages incertains : les interventions dont l'heure affichée est douteuse.

L'heure d'une intervention vient de ses mots, datés par Whisper. Elle est signalée comme
incertaine, à sa place dans la chronique et en résumé dans le contrôle qualité, quand :

- l'intervention dure moins d'un dixième de seconde, zéro milliseconde le plus souvent :
  aucun mot ne se prononce aussi vite, Whisper n'a pas su le situer ;
- son début ou sa fin vient d'une phrase rendue sans le détail des mots : seules les
  bornes de la phrase sont connues, à une seconde près environ ;
- son début ou sa fin vient d'un mot que Whisper plaçait hors de son enregistrement,
  dans le silence ajouté entre deux prises de parole (voir audio/batching.py) : ramené
  au bord de l'enregistrement, le mot a pu être dit un peu avant ou un peu après.

La voix non transcrite (datée par le détecteur de voix) et les phrases inventées par
Whisper ne sont pas concernées.
"""

from datetime import timedelta

from ..models import Utterance

# En dessous, une intervention est trop courte pour un mot réellement prononcé
MIN_PLAUSIBLE_DURATION = timedelta(milliseconds=100)


def timing_doubts(intervention: Utterance) -> list[str]:
    """Raisons de douter de l'heure affichée pour cette intervention (vide : aucune)."""
    if intervention.unrecognized or intervention.invented or not intervention.words:
        return []
    doubts: list[str] = []
    duration = intervention.end - intervention.start
    if duration <= timedelta(0):
        doubts.append("durée nulle")
    elif duration < MIN_PLAUSIBLE_DURATION:
        doubts.append(f"durée de {round(duration.total_seconds() * 1000)} ms")
    # Les mots qui fixent le début et la fin affichés
    edges = (intervention.words[0], max(intervention.words, key=lambda word: word.end))
    if not all(word.exact for word in edges):
        doubts.append("datée d'après la phrase entière, sans le détail des mots")
    if any(word.outside for word in edges):
        doubts.append("Whisper plaçait un mot hors de son enregistrement")
    return doubts
