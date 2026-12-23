"""Texte d'amorce envoyé à Whisper : une phrase de départ, puis le glossaire.

Whisper imite le style de ce texte, et reconnaît mieux les mots qu'il y a lus : c'est
ainsi qu'il apprend à écrire « Luskan » ou « Drizzt » plutôt qu'un mot qui leur ressemble.
Tout ici est de la logique pure, sans modèle : facile à tester.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

# Phrase d'amorce toujours envoyée à Whisper. Le modèle imite le style de son « prompt
# initial » : une phrase bien ponctuée l'incite à ponctuer. Sans elle, large-v3-turbo
# écrit souvent tout en minuscules et sans points (constaté sur la Pi).
BASE_PROMPT = (
    "Bonjour à tous ! Ce soir, on reprend la partie de jeu de rôle là où on s'était arrêtés."
)


# faster-whisper ne garde que les 223 DERNIERS jetons du texte d'amorce (la moitié du
# contexte du décodeur, 448, moins un) : un texte plus long perd son début, phrase
# d'amorce comprise. On construit donc un texte qui tient dans cette limite.
PROMPT_MAX_TOKENS = 448 // 2 - 1


def unique_terms(glossary: Sequence[str]) -> list[str]:
    """Termes sans doublons (sans tenir compte des majuscules), dans l'ordre du fichier."""
    seen: set[str] = set()
    terms = []
    for term in (t.strip() for t in glossary):
        if term and term.casefold() not in seen:
            seen.add(term.casefold())
            terms.append(term)
    return terms


def _compose_prompt(terms: Sequence[str]) -> str:
    return f"{BASE_PROMPT} Noms utilisés : {', '.join(terms)}." if terms else BASE_PROMPT


def build_initial_prompt(
    glossary: Sequence[str], fits: Callable[[str], bool] = lambda _prompt: True
) -> tuple[str, list[str]]:
    """Phrase d'amorce suivie des PREMIERS termes du glossaire, tant que ``fits`` l'accepte.

    L'ordre du fichier fait donc office de priorité : les noms les plus fréquents en haut.
    Renvoie le texte d'amorce et les termes retenus.
    """
    used: list[str] = []
    for term in unique_terms(glossary):
        if not fits(_compose_prompt([*used, term])):
            break
        used.append(term)
    return _compose_prompt(used), used


@dataclass(frozen=True, slots=True)
class GlossaryReport:
    prompt: str
    tokens: int
    used: list[str]
    ignored: list[str]
