"""Transcription de toutes les prises de parole d'une session, lot par lot.

Fait le lien entre l'audio (``audio.batching`` regroupe les prises de parole en lots) et
Whisper (``whisper``), puis nettoie le texte (``cleanup``) et rattache chaque phrase à la
prise de parole d'où elle vient. Utilisé par le passage de nuit et par le banc d'essai.
"""

import logging
import time
from collections.abc import Callable

from ..audio import AudioLoader, build_batches, load_audio
from ..models import AudioSegment, TimedText
from .cleanup import clean_text
from .whisper import ModelLoadError, Transcriber

logger = logging.getLogger(__name__)


class TranscriptionFailedError(RuntimeError):
    """Aucun lot n'a pu être transcrit : la session reste en attente plutôt que d'être
    publiée vide (et son audio supprimé)."""


# Une ligne de progression au plus toutes les 30 secondes, et toujours à la fin :
# assez pour savoir que ça avance, sans noyer les journaux d'une session de 3 heures
_PROGRESS_INTERVAL_S = 30.0


def _format_elapsed(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes} min {secs:02d} s" if minutes else f"{secs} s"


def transcribe_segments(
    segments: list[AudioSegment],
    transcriber: Transcriber,
    *,
    audio_loader: AudioLoader = load_audio,
    clock: Callable[[], float] = time.monotonic,
) -> list[tuple[AudioSegment, list[TimedText]]]:
    """Transcrit les prises de parole par lots (voir audio/batching.py), puis rattache chaque
    phrase à sa prise de parole d'origine, avec des temps relatifs à celle-ci.

    Un fichier ou un lot illisible est ignoré sans perdre toute la session. En revanche,
    un modèle impossible à charger, ou une session dont aucun lot ne passe, lève une
    erreur : mieux vaut réessayer la nuit suivante que publier une chronique vide.
    ``audio_loader`` et ``clock`` sont injectables pour les tests.
    """
    pieces_by_segment: dict[AudioSegment, list[TimedText]] = {}
    done = reported = batches = failed = 0
    started = last_report = clock()

    for batch in build_batches(segments, audio_loader):
        batches += 1
        logger.debug(
            "Lot de %s : %d prises de parole, %.0f s d'audio",
            batch.speaker_id,
            len(batch.placements),
            batch.duration,
        )
        try:
            pieces = transcriber.transcribe(batch.samples)
        except ModelLoadError:
            raise  # sans modèle, tous les lots échoueraient : on arrête tout de suite
        except Exception:
            failed += 1
            logger.exception(
                "Lot illisible ignoré (%d prises de parole de %s)",
                len(batch.placements),
                batch.speaker_id,
            )
            pieces = []

        for piece in pieces:
            text = clean_text(piece.text)
            if not text:
                continue
            placement = batch.locate(piece.start)
            pieces_by_segment.setdefault(placement.segment, []).append(
                TimedText(
                    start=piece.start - placement.offset,
                    end=piece.end - placement.offset,
                    text=text,
                )
            )

        done += len(batch.placements)
        now = clock()
        if now - last_report >= _PROGRESS_INTERVAL_S:
            _log_progress(done, len(segments), now - started)
            last_report, reported = now, done

    if segments and failed == batches:
        raise TranscriptionFailedError(
            f"Aucun des {batches} lots n'a pu être transcrit ({len(segments)} prises de parole)"
        )

    # Ligne finale, sauf si le dernier lot vient déjà d'être annoncé
    if done != reported or done == 0:
        _log_progress(done, len(segments), clock() - started)
    return list(pieces_by_segment.items())


def _log_progress(done: int, total: int, elapsed: float) -> None:
    logger.info(
        "… %d / %d prises de parole transcrites (%s écoulées)",
        done,
        total,
        _format_elapsed(elapsed),
    )
