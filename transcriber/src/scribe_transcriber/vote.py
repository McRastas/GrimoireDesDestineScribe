"""Vote entre les transcriptions de plusieurs modèles.

Principe : chaque modèle donne son texte ; pour chaque mot, on garde celui qu'une majorité
de modèles a entendu. Le premier texte sert de pivot : les autres lui sont alignés mot à
mot, et il tranche en cas d'égalité (mettre en premier le modèle le plus fiable).

Pour chaque mot du pivot, chaque modèle vote pour le mot qu'il a à cet endroit, ou pour
« rien » s'il ne l'a pas. Entre deux mots du pivot, un mot n'est ajouté que si une
majorité de modèles l'a entendu.

Le vote ne corrige que les erreurs que les modèles ne partagent pas : s'ils butent tous
sur le même nom propre, il ne change rien. Le texte obtenu est en minuscules et sans
ponctuation : c'est un outil de mesure, pas de rédaction.

    python -m scribe_transcriber.vote --reference texte.txt turbo.txt fr.txt small.txt
"""

import argparse
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from .metrics import align_words, normalize_words, word_error_rate

_NOTHING = ""  # vote pour « pas de mot ici »


def vote(hypotheses: Sequence[str]) -> str:
    systems = [normalize_words(text) for text in hypotheses]
    if not systems:
        return ""
    pivot = systems[0]

    # Une urne par mot du pivot, et une urne par intervalle entre deux mots du pivot
    word_votes = [Counter({word: 1}) for word in pivot]
    gap_votes = [Counter({(): 1}) for _ in range(len(pivot) + 1)]  # le pivot n'ajoute rien

    for other in systems[1:]:
        inserted: list[list[str]] = [[] for _ in range(len(pivot) + 1)]
        position = 0
        for pivot_word, other_word in align_words(pivot, other):
            if pivot_word is None:
                inserted[position].append(other_word or "")
            else:
                word_votes[position][other_word if other_word is not None else _NOTHING] += 1
                position += 1
        for gap, words in enumerate(inserted):
            gap_votes[gap][tuple(words)] += 1

    result: list[str] = []
    for gap in range(len(pivot) + 1):
        result.extend(_inserted_words(gap_votes[gap], len(systems)))
        if gap < len(pivot):
            word = _winner(word_votes[gap], pivot[gap])
            if word != _NOTHING:
                result.append(word)
    return " ".join(result)


def _winner(votes: Counter[str], pivot_word: str) -> str:
    """Le mot le plus cité ; en cas d'égalité, celui du pivot."""
    top = max(votes.values())
    if votes[pivot_word] == top:
        return pivot_word
    return next(word for word, count in votes.items() if count == top)


def _inserted_words(votes: Counter[tuple[str, ...]], voters: int) -> tuple[str, ...]:
    """Des mots ne sont ajoutés que si une majorité stricte de modèles les a entendus."""
    words, count = votes.most_common(1)[0]
    return words if words and count > voters / 2 else ()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m scribe_transcriber.vote",
        description="Vote mot à mot entre plusieurs transcriptions, comparé au texte lu.",
    )
    parser.add_argument("--reference", type=Path, required=True, help="texte lu, en .txt")
    parser.add_argument(
        "transcriptions",
        type=Path,
        nargs="+",
        help="un fichier par modèle ; le premier tranche les égalités",
    )
    parser.add_argument("--output", type=Path, help="où écrire le texte issu du vote")
    args = parser.parse_args(argv)

    reference = args.reference.read_text(encoding="utf-8")
    texts = [path.read_text(encoding="utf-8") for path in args.transcriptions]
    voted = vote(texts)

    rows = [(path.stem, text) for path, text in zip(args.transcriptions, texts, strict=True)]
    rows.append((f"vote ({len(texts)} modèles)", voted))
    width = max(len(name) for name, _ in rows)
    print(f"Référence : {len(normalize_words(reference))} mots\n")
    for name, text in sorted(rows, key=lambda row: word_error_rate(reference, row[1])):
        print(f"{name:<{width}}  {word_error_rate(reference, text):6.1%} d'erreurs")
    if args.output:
        args.output.write_text(voted + "\n", encoding="utf-8")
        print(f"\nTexte du vote écrit dans {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
