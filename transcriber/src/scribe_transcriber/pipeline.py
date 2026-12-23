"""Enchaînement complet pour une session : audio → texte → Markdown → Discord."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .batching import AudioLoader, build_batches
from .config import Settings
from .loudness import TARGET_DBFS, LevelingLoader
from .merge import build_utterances, merge_consecutive
from .models import AudioSegment, SessionInfo, TimedText
from .publish import Publisher
from .render import render_markdown, render_summary, transcript_filename
from .storage import (
    archive_session,
    find_pending_sessions,
    list_segments,
    load_session,
    mark_published,
    purge_audio,
    transcript_path,
    write_transcript,
)
from .text_cleanup import clean_text
from .transcribe import ModelLoadError, Transcriber, load_audio

logger = logging.getLogger(__name__)


class TranscriptionFailedError(RuntimeError):
    """Aucun lot n'a pu être transcrit : la session reste en attente plutôt que d'être
    publiée vide (et son audio supprimé)."""


# Une ligne de progression au plus toutes les 30 secondes, et toujours à la fin :
# assez pour savoir que ça avance, sans noyer les journaux d'une session de 3 heures
_PROGRESS_INTERVAL_S = 30.0


@dataclass(frozen=True, slots=True)
class SessionResult:
    session_id: str
    transcript: Path
    published: bool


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
    """Transcrit les prises de parole par lots (voir batching.py), puis rattache chaque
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


def _log_levels(session: SessionInfo, levels: dict[str, float]) -> None:
    """Volume d'origine de chaque joueur : un micro bien plus faible que les autres se
    repère ici (au-delà de 10 dB d'écart, la mise à niveau atteint ses limites)."""
    if not levels:
        return
    described = ", ".join(
        f"{session.speaker_name(speaker)} {level:.0f} dB"
        for speaker, level in sorted(levels.items(), key=lambda item: item[1], reverse=True)
    )
    logger.info("Volume d'origine par joueur (ramené à %.0f dB) : %s", TARGET_DBFS, described)


def build_transcript(
    session: SessionInfo,
    settings: Settings,
    transcriber: Transcriber,
    audio_loader: AudioLoader = load_audio,
) -> Path:
    segments = list_segments(session)
    logger.info("Session %s : %d prises de parole à transcrire", session.session_id, len(segments))
    leveler = LevelingLoader(audio_loader) if settings.normalize_volume else None
    transcribed = transcribe_segments(segments, transcriber, audio_loader=leveler or audio_loader)
    if leveler is not None:
        _log_levels(session, leveler.levels_by_speaker())
    utterances = merge_consecutive(build_utterances(session, transcribed), settings.merge_gap)
    markdown = render_markdown(
        session, utterances, settings.timezone, block_minutes=settings.block_minutes
    )
    return write_transcript(session, markdown)


def process_session(
    directory: Path,
    *,
    settings: Settings,
    transcriber: Transcriber,
    publisher: Publisher | None,
    audio_loader: AudioLoader = load_audio,
) -> SessionResult:
    """Traite une session. ``publisher=None`` : transcription seule (mode essai).

    Si ``transcript.md`` existe déjà (essai précédent, ou publication échouée), il est
    réutilisé tel quel : on peut le relire et le corriger à la main avant publication,
    et on ne refait pas des heures de calcul. Supprimer le fichier force une nouvelle transcription.
    """
    session = load_session(directory)
    transcript = transcript_path(session)
    if transcript.exists():
        logger.info("Session %s : transcription existante réutilisée", session.session_id)
    else:
        transcript = build_transcript(session, settings, transcriber, audio_loader)
        logger.info("Session %s : transcription écrite dans %s", session.session_id, transcript)

    if publisher is None:
        return SessionResult(session.session_id, transcript, published=False)

    publisher.publish(
        summary=render_summary(session, settings.timezone),
        file_path=transcript,
        filename=transcript_filename(session, settings.timezone),
    )
    mark_published(session)
    _dispose_audio(session, settings)
    return SessionResult(session.session_id, transcript, published=True)


def _dispose_audio(session: SessionInfo, settings: Settings) -> None:
    """Après publication : conserver l'audio dans enregistrements/ si c'était demandé au
    lancement de l'écoute, le laisser en place (SCRIBE_KEEP_AUDIO), ou le supprimer."""
    if session.keep_audio:
        try:
            archived = archive_session(session, settings.data_dir, move_audio=True)
        except Exception:
            # L'enregistrement devait être gardé : en cas de problème, on ne supprime rien
            logger.exception(
                "Impossible de conserver l'enregistrement de %s : audio laissé en place",
                session.session_id,
            )
            return
        logger.info("Enregistrement conservé dans %s", archived)
    elif not settings.keep_audio:
        purge_audio(session)


def process_pending(
    settings: Settings,
    *,
    transcriber: Transcriber,
    publisher: Publisher | None,
    audio_loader: AudioLoader = load_audio,
) -> int:
    """Traite toutes les sessions en attente. Renvoie le nombre d'échecs.

    Une session en échec est simplement journalisée : elle reste en attente et sera
    retentée au prochain passage, sans bloquer les suivantes.
    """
    pending = find_pending_sessions(settings.data_dir)
    if not pending:
        logger.info("Aucune session en attente.")
        return 0

    failures = 0
    for directory in pending:
        try:
            process_session(
                directory,
                settings=settings,
                transcriber=transcriber,
                publisher=publisher,
                audio_loader=audio_loader,
            )
        except Exception:
            failures += 1
            logger.exception("Échec de la session %s, retentée au prochain passage", directory.name)
    return failures
