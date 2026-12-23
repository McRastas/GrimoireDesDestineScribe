"""Comparaison de textes mot à mot : taux d'erreur et alignement.

Utilisé par le banc d'essai et par le vote entre modèles.
"""

import re
from collections.abc import Sequence

_WORDS = re.compile(r"\w+")

# Au-delà, l'alignement (tableau de n fois m cases) prendrait trop de mémoire et de temps :
# ces outils servent aux essais sur quelques minutes de texte, pas à une partie entière.
MAX_ALIGNMENT_CELLS = 25_000_000

# Poids de l'alignement, ceux de l'outil d'évaluation de référence sclite : un remplacement
# coûte un peu plus qu'un ajout ou un oubli. Ainsi, entre « 2 remplacements » et « 1 ajout
# + 1 oubli », l'alignement choisit le second, qui met face à face les mots identiques.
_SUBSTITUTION_COST = 4
_GAP_COST = 3


def normalize_words(text: str) -> list[str]:
    """Mots en minuscules, sans ponctuation : la comparaison porte sur ce qui a été dit."""
    return _WORDS.findall(text.lower())


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Distance d'édition en mots (insertions, suppressions, substitutions) divisée par
    le nombre de mots de la référence. Calcul classique par programmation dynamique."""
    ref, hyp = normalize_words(reference), normalize_words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    previous = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, start=1):
        current = [i] + [0] * len(hyp)
        for j, hyp_word in enumerate(hyp, start=1):
            current[j] = min(
                previous[j] + 1,  # mot de la référence absent de la transcription
                current[j - 1] + 1,  # mot en trop dans la transcription
                previous[j - 1] + (ref_word != hyp_word),  # mot remplacé (ou identique)
            )
        previous = current
    return previous[-1] / len(ref)


def align_words(first: Sequence[str], second: Sequence[str]) -> list[tuple[str | None, str | None]]:
    """Aligne deux suites de mots au moindre nombre de corrections.

    Renvoie des paires : (mot, mot) pour deux mots face à face (identiques ou non),
    (mot, None) pour un mot de ``first`` absent de ``second``, et (None, mot) pour un mot
    de ``second`` en plus.
    """
    n, m = len(first), len(second)
    if n * m > MAX_ALIGNMENT_CELLS:
        raise ValueError(f"Textes trop longs pour être alignés ({n} et {m} mots)")

    def pair_cost(i: int, j: int) -> int:
        return 0 if first[i - 1] == second[j - 1] else _SUBSTITUTION_COST

    dist = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dist[i][0] = i * _GAP_COST
    for j in range(1, m + 1):
        dist[0][j] = j * _GAP_COST
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            dist[i][j] = min(
                dist[i - 1][j] + _GAP_COST,
                dist[i][j - 1] + _GAP_COST,
                dist[i - 1][j - 1] + pair_cost(i, j),
            )

    # Remontée depuis la fin : on reconstitue le chemin qui a donné la distance minimale
    pairs: list[tuple[str | None, str | None]] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0 and dist[i][j] == dist[i - 1][j - 1] + pair_cost(i, j):
            pairs.append((first[i - 1], second[j - 1]))
            i, j = i - 1, j - 1
        elif i > 0 and dist[i][j] == dist[i - 1][j] + _GAP_COST:
            pairs.append((first[i - 1], None))
            i -= 1
        else:
            pairs.append((None, second[j - 1]))
            j -= 1
    pairs.reverse()
    return pairs
