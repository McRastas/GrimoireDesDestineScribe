"""Commande du passage de nuit : transcrit les sessions terminées et publie les chroniques.

    scribe-transcriber [--session ID] [--dry-run] [-v]
    python -m scribe_transcriber …          (même chose : c'est ce que lance l'image Docker)

Codes de sortie : 0 tout va bien, 1 au moins une session en échec, 2 configuration invalide.
"""

import argparse
import logging
from collections.abc import Sequence

from ..chronicle import Publisher, WebhookPublisher
from ..config import ConfigError, Settings
from ..narration import LanguageModel, LocalModel
from ..pipeline import process_pending, process_session
from ..storage import ConsentFormatError, load_consents, sessions_root
from ..transcription import WhisperTranscriber

# Le journal du paquet entier : -v y règle le niveau de détail de tous les modules
logger = logging.getLogger("scribe_transcriber")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scribe-transcriber",
        description="Transcrit les sessions terminées et publie les chroniques sur Discord.",
    )
    parser.add_argument("--session", help="ne traiter que cette session (nom du dossier)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="écrire transcript.md (et recit.md) sans publier (le passage suivant publiera)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="affiche chaque lot et chaque phrase dès qu'elle est reconnue",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s : %(message)s",
    )
    if args.verbose:
        # Détail pour notre code seulement : les bibliothèques restent discrètes
        logging.getLogger("scribe_transcriber").setLevel(logging.DEBUG)
    # Chaque requête vers Hugging Face (vérification du modèle en cache) est journalisée
    # en INFO par la bibliothèque HTTP : sans intérêt ici, on ne garde que les problèmes
    for noisy in ("httpx", "httpx2", "httpcore", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    try:
        return run(args)
    except KeyboardInterrupt:
        # Rien n'est perdu : transcript.md n'est écrit qu'en fin de session
        logger.warning(
            "Interrompu. Les sessions non terminées seront reprises au prochain passage."
        )
        return 130  # convention Unix pour un arrêt par Ctrl+C


def run(args: argparse.Namespace) -> int:
    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        logger.error("Configuration invalide : %s", exc)
        return 2
    try:
        # Vérifié d'emblée : sans les choix des joueurs, aucune session ne peut être traitée
        load_consents(settings.data_dir)
    except ConsentFormatError as exc:
        logger.error("%s", exc)
        return 2

    publisher: Publisher | None = None
    if not args.dry_run:
        if settings.webhook_url is None:
            logger.error("SCRIBE_WEBHOOK_URL est vide : renseigne-la, ou utilise --dry-run.")
            return 2
        publisher = WebhookPublisher(
            settings.webhook_url, mode=settings.publish_mode, bot_token=settings.discord_token
        )

    transcriber = WhisperTranscriber.from_settings(settings)
    language_model: LanguageModel | None = None
    if settings.narration is not None:
        language_model = LocalModel(settings.narration)
        logger.info(
            "Récit par le modèle local %s (%s)", settings.narration.model, settings.narration.url
        )

    if args.session:
        directory = sessions_root(settings.data_dir) / args.session
        if not directory.is_dir():
            logger.error("Session introuvable : %s", directory)
            return 2
        process_session(
            directory,
            settings=settings,
            transcriber=transcriber,
            publisher=publisher,
            language_model=language_model,
        )
        return 0

    failures = process_pending(
        settings, transcriber=transcriber, publisher=publisher, language_model=language_model
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
