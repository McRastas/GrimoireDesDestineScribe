"""Contrôles du récit : ce que le modèle a pu inventer.

- une réplique citée doit se retrouver mot pour mot dans la transcription du passage
  (accents, majuscules et ponctuation mis à part) : sinon, elle est écartée ;
- un nom propre du récit doit apparaître dans ce que le modèle a lu (transcription,
  contexte de campagne, noms connus, pseudos) : sinon, il est signalé, à vérifier.
"""

import re
import unicodedata
from collections.abc import Iterable

_NON_WORD = re.compile(r"[^\w]+")
# Un mot qui commence par une majuscule (apostrophe droite ou typographique, \u2019)
_CAPITALIZED = re.compile(r"\b[A-ZÀ-ÖØ-Þ][\w'\u2019-]+")
# Ce qui précède un début de phrase : une majuscule y est normale. Le premier mot d'une
# puce (« - Xanathar, maître des voleurs ») est vérifié : c'est souvent un nom.
_SENTENCE_START = re.compile(r"(^|[.!?…:«\"“—–(])\s*$")
MAX_NAMES = 10


def normalize(text: str) -> str:
    """Minuscules, sans accents ni ponctuation, espaces simples."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(_NON_WORD.sub(" ", plain).split())


def quote_found(quote: str, spoken: str) -> bool:
    """La réplique se lit-elle telle quelle dans ce qui a été dit ?"""
    wanted = normalize(quote)
    return len(wanted) >= 3 and f" {wanted} " in f" {normalize(spoken)} "


def vocabulary(texts: Iterable[str]) -> set[str]:
    """Mots connus, normalisés : ce que le modèle avait sous les yeux."""
    words: set[str] = set()
    for text in texts:
        words.update(normalize(text).split())
    return words


def names_to_check(text: str, known: set[str]) -> list[str]:
    """Noms propres du récit absents de ``known``, dans l'ordre d'apparition."""
    found: list[str] = []
    for line in text.splitlines():
        for match in _CAPITALIZED.finditer(line):
            if _SENTENCE_START.search(line[: match.start()]):
                continue  # début de phrase : la majuscule ne dit rien
            name = match.group().strip("'\u2019-")
            parts = normalize(name).split()
            if parts and not all(part in known for part in parts) and name not in found:
                found.append(name)
    return found[:MAX_NAMES]
