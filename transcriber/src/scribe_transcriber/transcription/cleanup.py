"""Retrait des défauts connus de Whisper, et rien d'autre.

Le texte doit rester celui qui a été prononcé : pas de reformulation, pas de mot retiré ni
ajouté, hésitations comprises (« euh »). Seul ce que Whisper invente est traité, et
toujours signalé dans la chronique, jamais effacé en silence :
- des phrases apprises sur des vidéos sous-titrées, qu'il « entend » dans le silence :
  repérées ici (``is_hallucination``), affichées à part dans la chronique ;
- des boucles, le même bout de phrase répété au moins 4 fois de suite : réduites à une
  seule fois, avec une note qui dit combien de fois il était répété.
La transcription brute, sans aucun traitement, est gardée à côté de la chronique.
La mise au propre (style, jeu et hors-jeu, récit) revient à un second traitement.
"""

import re
from collections.abc import Sequence
from typing import Protocol

# Phrases que Whisper invente sur du silence ou du bruit, apprises sur des vidéos sous-titrées.
# Un morceau qui en contient une est entièrement écarté.
_HALLUCINATIONS = (
    re.compile(r"amara\.org", re.IGNORECASE),
    re.compile(r"sous-titr(?:age|es?|é)", re.IGNORECASE),
    re.compile(r"merci d'avoir regardé", re.IGNORECASE),
    re.compile(r"abonnez-vous", re.IGNORECASE),
)

# Boucle de Whisper : le même bout de phrase (5 caractères ou plus, suivi d'un espace ou
# d'une ponctuation) répété au moins 4 fois de suite. Trois fois reste naturel à l'oral
# (« non, non, non »), au-delà c'est presque toujours une boucle.
_REPEATED_PHRASE = re.compile(r"(\b[^\W\d_].{4,}?[\s,.!?…]+)\1{3,}", re.IGNORECASE)

_SPACES = re.compile(r"\s{2,}")


def is_hallucination(text: str) -> bool:
    """Phrase que Whisper invente sur du silence : à écarter entièrement."""
    return any(pattern.search(text) for pattern in _HALLUCINATIONS)


def collapse_repetitions(text: str) -> str:
    """« Je ne sais pas. Je ne sais pas. Je ne sais pas. Je ne sais pas. » → une seule fois."""
    return collapse_text_loops(text)[0]


def collapse_text_loops(text: str) -> tuple[str, list[str]]:
    """Comme ``collapse_repetitions``, avec une note par boucle réduite.

    Pour une phrase sans le détail des mots. Avec les mots, voir ``collapse_repeated_words``.
    """
    notes: list[str] = []

    def keep_once(match: re.Match[str]) -> str:
        phrase = match.group(1)
        notes.append(loop_note(phrase.strip(), len(match.group(0)) // len(phrase)))
        return phrase

    # L'espace ajouté permet de reconnaître aussi la dernière répétition, en fin de texte
    collapsed = _REPEATED_PHRASE.sub(keep_once, text + " ")
    return _SPACES.sub(" ", collapsed).strip(), notes


def loop_note(phrase: str, count: int) -> str:
    """Note affichée dans la chronique à la place des répétitions retirées."""
    return f"Boucle de Whisper réduite : « {phrase} » répété {count} fois"


class _HasText(Protocol):
    @property
    def text(self) -> str: ...


# Mot ramené à ses lettres, pour comparer « Sais, » et « sais. »
_NOT_A_LETTER = re.compile(r"[^\w']+")
# Plus longue suite de mots recherchée comme boucle
_MAX_LOOP_WORDS = 10
_MIN_LOOP_LETTERS = 5
_MIN_LOOP_COUNT = 4


def collapse_repeated_words[W: _HasText](words: Sequence[W]) -> tuple[list[W], list[str]]:
    """Même règle que ``collapse_repetitions``, mais sur la liste des mots : la première
    occurrence est gardée avec ses horodatages, les répétitions suivantes sont retirées.
    Renvoie les mots gardés et une note par boucle réduite.

    Une suite de mots compte comme boucle si elle fait au moins 5 lettres et revient au
    moins 4 fois de suite (« non, non, non » reste : c'est naturel à l'oral).
    """
    tokens = [_NOT_A_LETTER.sub("", word.text.lower()) for word in words]
    kept: list[W] = []
    notes: list[str] = []
    index = 0
    while index < len(words):
        loop = _find_loop(tokens, index)
        if loop is None:
            kept.append(words[index])
            index += 1
            continue
        size, count = loop
        once = words[index : index + size]
        kept.extend(once)
        notes.append(loop_note("".join(word.text for word in once).strip(), count))
        index += size * count
    return kept, notes


def _find_loop(tokens: Sequence[str], index: int) -> tuple[int, int] | None:
    """(nombre de mots de la boucle, nombre de répétitions) si une boucle commence ici."""
    for size in range(1, _MAX_LOOP_WORDS + 1):
        if index + size * _MIN_LOOP_COUNT > len(tokens):
            return None
        phrase = list(tokens[index : index + size])
        if not all(phrase) or sum(len(token) for token in phrase) < _MIN_LOOP_LETTERS:
            continue
        count = 1
        while list(tokens[index + count * size : index + (count + 1) * size]) == phrase:
            count += 1
        if count >= _MIN_LOOP_COUNT:
            return size, count
    return None
