"""Commande ``scribe-essai`` : retranscrit une session enregistrée, pour tester un réglage.

    scribe-essai --list        sessions qui ont encore leur audio
    scribe-essai <session>     écrit data/essais/<session>_<modèle>.md
                               et, à côté, la transcription brute (….brut.json)
                               et, si un modèle de langage est configuré, le récit
                               (….recit-<modèle de langage>.md)

La session peut être conservée (``enregistrements/``) ou encore en attente (``sessions/``) :
il suffit qu'elle ait son audio. La chronique d'essai est exactement celle qui serait
publiée, mais **rien n'est publié**, et la chronique de la session elle-même
(``transcript.md``) n'est pas touchée : on peut recommencer autant de fois qu'on veut.

Pour essayer un autre réglage, on le change le temps d'un essai (``-e`` de Docker) :
un autre modèle (``SCRIBE_WHISPER_MODEL``), d'autres tranches (``SCRIBE_BLOCK_MINUTES``),
sans mise à niveau du volume (``SCRIBE_NORMALIZE_VOLUME``)… Le nom du fichier contient le
modèle : les essais de plusieurs modèles se comparent côte à côte.

Les refus des joueurs s'appliquent comme la nuit (voir ``storage/consents.py``) : la voix
de quelqu'un qui a refusé d'être enregistré n'est jamais retranscrite, même pour un essai.
"""

import argparse
import logging
import re
import time
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from ..audio import ActivityDetector, AudioLoader, load_audio
from ..chronicle import format_duration
from ..config import ConfigError, Settings
from ..narration import LanguageModel, LocalModel, NarrationError
from ..pipeline import narrate, render_chronicle
from ..storage import (
    ARCHIVES_DIRNAME,
    PUBLISHED_MARKER,
    ConsentFormatError,
    SessionFormatError,
    apply_latest_choices,
    audio_sessions,
    has_audio,
    load_consents,
    load_session,
    trials_root,
    write_json_atomic,
    write_text_atomic,
)
from ..transcription import (
    ModelLoadError,
    Transcriber,
    TranscriptionFailedError,
    WhisperTranscriber,
    short_name,
)

# Le journal du paquet entier, comme le passage de nuit : -v y règle le niveau de détail
logger = logging.getLogger("scribe_transcriber")

# Problèmes prévus, expliqués en une ligne ; tout autre problème affiche le détail complet
TRIAL_ERRORS = (ConsentFormatError, SessionFormatError, ModelLoadError, TranscriptionFailedError)


def trial_path(data_dir: Path, session_id: str, model: str) -> Path:
    """``data/essais/<session>_<modèle>.md`` : un fichier par modèle, pour comparer."""
    return trials_root(data_dir) / f"{session_id}_{short_name(model)}.md"


def raw_trial_path(chronicle: Path) -> Path:
    """La transcription brute d'un essai, à côté de sa chronique : ``….brut.json``."""
    return chronicle.with_name(chronicle.name.removesuffix(".md") + ".brut.json")


def story_trial_path(chronicle: Path, model: str) -> Path:
    """Le récit d'un essai, à côté de sa chronique : ``….recit-<modèle de langage>.md``.
    Le nom du modèle y figure : les récits de plusieurs modèles se comparent côte à côte."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", model).strip("-") or "modele"
    return chronicle.with_name(chronicle.name.removesuffix(".md") + f".recit-{safe}.md")


def run_trial(
    directory: Path,
    settings: Settings,
    transcriber: Transcriber,
    audio_loader: AudioLoader = load_audio,
    activity_detector: ActivityDetector | None = None,
    language_model: LanguageModel | None = None,
) -> Path | None:
    """Retranscrit la session et écrit sa chronique d'essai, et son récit si un modèle de
    langage est configuré (un récit impossible n'empêche pas l'essai : il est signalé).

    Renvoie le fichier écrit, ou ``None`` s'il ne reste personne à retranscrire (tous les
    joueurs se sont rétractés). Appliquer les refus est la seule modification que l'essai
    peut faire à la session, comme la nuit ; ``transcript.md`` et ``.published`` restent
    tels quels.
    """
    session = apply_latest_choices(load_session(directory), load_consents(settings.data_dir))
    if not has_audio(session.directory):
        return None
    output = trial_path(settings.data_dir, session.session_id, settings.whisper_model)
    raw_output = raw_trial_path(output)
    chronicle = render_chronicle(
        session, settings, transcriber, audio_loader, activity_detector, raw_file=raw_output.name
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(raw_output, chronicle.raw)
    write_text_atomic(output, chronicle.markdown)
    if settings.narration is not None:
        model = language_model or LocalModel(settings.narration)
        try:
            story = narrate(session, chronicle.raw, settings, model)
        except NarrationError as exc:
            logger.warning("Récit d'essai impossible : %s", exc)
        else:
            story_output = story_trial_path(output, model.name)
            write_text_atomic(story_output, story)
            logger.info("Récit d'essai écrit dans %s", story_output)
    return output


def describe(directory: Path) -> str:
    """Une ligne de la liste : nom, où elle est, durée, participants."""
    if directory.parent.name == ARCHIVES_DIRNAME:
        where = "conservée"
    elif (directory / PUBLISHED_MARKER).exists():
        where = "publiée, audio gardé"
    else:
        where = "en attente"
    try:
        session = load_session(directory)
    except SessionFormatError:
        return f"  {directory.name}  ({where}, session.json illisible)"
    names = ", ".join(session.participants.values()) or "aucun participant"
    return f"  {directory.name}  ({where})  {format_duration(session.duration)}  {names}"


def listing(data_dir: Path) -> str:
    sessions = audio_sessions(data_dir)
    if not sessions:
        return "Aucune session n'a encore son audio : rien à retranscrire."
    return "Sessions qui ont encore leur audio :\n" + "\n".join(
        describe(directory) for directory in sessions.values()
    )


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scribe-essai",
        description="Retranscrit une session enregistrée sans rien publier (essai de réglage).",
    )
    parser.add_argument("session", nargs="?", help="nom du dossier de la session (voir --list)")
    parser.add_argument(
        "--list", action="store_true", help="lister les sessions qui ont encore leur audio"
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
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if args.verbose:
        logging.getLogger("scribe_transcriber").setLevel(logging.DEBUG)
    for noisy in ("httpx", "httpx2", "httpcore", "huggingface_hub", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        logger.error("Configuration invalide : %s", exc)
        return 2

    name = (args.session or "").strip()
    if args.list or not name:
        print(listing(settings.data_dir))
        # Sans nom de session, c'est une erreur ; un $SESSION vide tombe ici aussi
        return 0 if args.list else 2
    directory = audio_sessions(settings.data_dir).get(name)
    if directory is None:
        logger.error("Session introuvable, ou sans audio : %s", name)
        print(listing(settings.data_dir))
        return 2

    logger.info("Essai sur %s avec le modèle %s…", name, settings.whisper_model)
    started = time.monotonic()
    try:
        output = run_trial(directory, settings, WhisperTranscriber.from_settings(settings))
    except TRIAL_ERRORS as exc:
        logger.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        # La chronique d'essai n'est écrite qu'à la fin : rien de partiel n'est laissé
        logger.warning("Essai interrompu : rien n'a été écrit.")
        return 130
    if output is None:
        logger.error("Plus personne à retranscrire : tous les joueurs se sont rétractés.")
        return 1
    elapsed = format_duration(timedelta(seconds=time.monotonic() - started))
    logger.info("Chronique d'essai écrite dans %s (calcul : %s)", output, elapsed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
