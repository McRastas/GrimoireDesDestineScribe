"""Commande ``scribe-relecture`` : refait le récit d'une session, sans relancer Whisper.

    scribe-relecture <session>                 récit tiré de la transcription brute
    scribe-relecture <session> --brut FICHIER  … d'une transcription brute précise

Le récit part de la transcription brute (``transcription-brute.json`` de la session, ou à
défaut celle du dernier essai, ``data/essais/<session>_….brut.json``) : il ne faut que
quelques minutes au modèle de langage, contre des heures à Whisper. De quoi régler le
contexte de campagne (``data/campagne.md``) ou comparer plusieurs modèles.

Le récit est écrit dans ``data/essais/<session>_<modèle Whisper>.recit-<modèle>.md`` :
**rien n'est publié**, et le récit de la session (``recit.md``) n'est pas touché. Les refus
des joueurs s'appliquent : la voix de quelqu'un qui a refusé d'être enregistré n'y est pas.
"""

import argparse
import json
import logging
import time
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from ..chronicle import format_duration
from ..config import ConfigError, Settings
from ..narration import LocalModel, NarrationError
from ..pipeline import narrate
from ..storage import (
    RAW_TRANSCRIPT_FILE,
    ConsentFormatError,
    SessionFormatError,
    find_session_dir,
    load_consents,
    load_session,
    trials_root,
    write_text_atomic,
)
from ..transcription import short_name
from .trial import story_trial_path

logger = logging.getLogger("scribe_transcriber")


def find_raw_transcript(data_dir: Path, directory: Path) -> Path | None:
    """La transcription brute de la session, sinon celle de son essai le plus récent."""
    own = directory / RAW_TRANSCRIPT_FILE
    if own.exists():
        return own
    trials = sorted(
        trials_root(data_dir).glob(f"{directory.name}_*.brut.json"),
        key=lambda path: path.stat().st_mtime,
    )
    return trials[-1] if trials else None


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scribe-relecture",
        description="Refait le récit d'une session sans relancer Whisper, sans rien publier.",
    )
    parser.add_argument("session", help="nom du dossier de la session")
    parser.add_argument("--brut", type=Path, help="transcription brute à utiliser (….brut.json)")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        logger.error("Configuration invalide : %s", exc)
        return 2
    if settings.narration is None:
        logger.error("SCRIBE_NARRATION_URL est vide : aucun modèle de langage configuré.")
        return 2

    directory = find_session_dir(settings.data_dir, args.session.strip())
    if directory is None:
        logger.error("Session introuvable : %s", args.session)
        return 2
    raw_file = args.brut or find_raw_transcript(settings.data_dir, directory)
    if raw_file is None or not raw_file.exists():
        logger.error("Aucune transcription brute pour %s : lance d'abord un essai.", directory.name)
        return 2

    try:
        session = load_session(directory)
        refused = load_consents(settings.data_dir).refused
        content = json.loads(raw_file.read_text(encoding="utf-8"))
    except (ConsentFormatError, SessionFormatError, OSError, ValueError) as exc:
        logger.error("%s", exc)
        return 1

    model = LocalModel(settings.narration)
    logger.info("Récit de %s par %s, à partir de %s…", directory.name, model.name, raw_file.name)
    started = time.monotonic()
    try:
        story = narrate(session, content, settings, model, exclude=refused)
    except (NarrationError, ValueError) as exc:
        logger.error("Récit impossible : %s", exc)
        return 1

    whisper = short_name(str(content.get("model", "whisper")))
    chronicle = trials_root(settings.data_dir) / f"{directory.name}_{whisper}.md"
    output = story_trial_path(chronicle, model.name)
    output.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(output, story)
    elapsed = format_duration(timedelta(seconds=time.monotonic() - started))
    logger.info("Récit écrit dans %s (calcul : %s)", output, elapsed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
