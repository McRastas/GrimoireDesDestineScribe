"""Vérifie ce que Whisper retiendra réellement du glossaire.

    python -m scribe_transcriber.glossary

Whisper n'accepte qu'un texte d'amorce de 223 jetons : seuls les premiers termes du
fichier sont utilisés. Cette commande charge le modèle configuré (une quinzaine de
secondes) et affiche les termes retenus, le premier ignoré, et le texte exact envoyé.
"""

import logging
import sys
from collections.abc import Sequence

from .config import ConfigError, Settings
from .transcribe import PROMPT_MAX_TOKENS, ModelLoadError, WhisperTranscriber

logger = logging.getLogger("scribe_transcriber.glossary")


def main(argv: Sequence[str] | None = None) -> int:
    del argv  # aucune option
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        print(f"Configuration invalide : {exc}", file=sys.stderr)
        return 2
    if not settings.glossary:
        print("Aucun glossaire : data/glossaire.txt est absent ou vide.")
        return 0

    try:
        report = WhisperTranscriber.from_settings(settings).glossary_report()
    except ModelLoadError as exc:
        print(exc, file=sys.stderr)
        return 2

    total = len(report.used) + len(report.ignored)
    print(f"Modèle : {settings.whisper_model}")
    print(f"Termes utilisés : {len(report.used)} sur {total}")
    print(f"Texte d'amorce : {report.tokens} jetons sur {PROMPT_MAX_TOKENS} possibles")
    if report.ignored:
        following = ", ".join(report.ignored[:10])
        print(f"Premiers termes ignorés : {following}{' …' if len(report.ignored) > 10 else ''}")
        print("Pour en faire entrer d'autres : les remonter dans le fichier, ou retirer des")
        print("termes moins utiles au-dessus d'eux.")
    print(f"\nTexte envoyé à Whisper :\n{report.prompt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
