"""Commande ``scribe-vote`` : vote entre les transcriptions de plusieurs modèles.

    scribe-vote --reference texte.txt turbo.txt fr.txt small.txt

Le premier fichier tranche les égalités : mettre en premier le modèle le plus fiable.
Le principe du vote est expliqué dans ``bench/vote.py``.
"""

import argparse
from collections.abc import Sequence
from pathlib import Path

from ..bench import normalize_words, vote, word_error_rate


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scribe-vote",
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
