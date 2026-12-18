"""Enchaînement complet pour une session : audio → texte → Markdown → Discord."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .config import Settings
from .merge import build_utterances, merge_consecutive
from .models import AudioSegment, SessionInfo, TimedText
from .publish import Publisher
from .render import render_markdown, render_summary, transcript_filename
from .storage import (
    find_pending_sessions,
    list_segments,
    load_session,
    mark_published,
    purge_audio,
    transcript_path,
    write_transcript,
)
from .text_cleanup import clean_text
from .transcribe import Transcriber

logger = logging.getLogger(__name__)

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
    clock: Callable[[], float] = time.monotonic,
) -> list[tuple[AudioSegment, list[TimedText]]]:
    """Transcrit chaque segment. Un fichier illisible est ignoré sans perdre toute la session.

    ``clock`` est injectable pour tester l'affichage de la progression sans attendre.
    """
    results: list[tuple[AudioSegment, list[TimedText]]] = []
    started = last_report = clock()
    for index, segment in enumerate(segments, start=1):
        try:
            pieces = transcriber.transcribe(segment.path)
        except Exception:
            logger.exception("Segment illisible, ignoré : %s", segment.path)
            continue
        cleaned = [
            TimedText(start=piece.start, end=piece.end, text=text)
            for piece in pieces
            if (text := clean_text(piece.text))
        ]
        results.append((segment, cleaned))

        now = clock()
        if index == len(segments) or now - last_report >= _PROGRESS_INTERVAL_S:
            logger.info(
                "… %d / %d prises de parole transcrites (%s écoulées)",
                index,
                len(segments),
                _format_elapsed(now - started),
            )
            last_report = now
    return results


def build_transcript(session: SessionInfo, settings: Settings, transcriber: Transcriber) -> Path:
    segments = list_segments(session)
    logger.info("Session %s : %d prises de parole à transcrire", session.session_id, len(segments))
    transcribed = transcribe_segments(segments, transcriber)
    utterances = merge_consecutive(build_utterances(session, transcribed), settings.merge_gap)
    return write_transcript(session, render_markdown(session, utterances, settings.timezone))


def process_session(
    directory: Path,
    *,
    settings: Settings,
    transcriber: Transcriber,
    publisher: Publisher | None,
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
        transcript = build_transcript(session, settings, transcriber)
        logger.info("Session %s : transcription écrite dans %s", session.session_id, transcript)

    if publisher is None:
        return SessionResult(session.session_id, transcript, published=False)

    publisher.publish(
        summary=render_summary(session, settings.timezone),
        file_path=transcript,
        filename=transcript_filename(session, settings.timezone),
    )
    mark_published(session)
    if not settings.keep_audio:
        purge_audio(session)
    return SessionResult(session.session_id, transcript, published=True)


def process_pending(
    settings: Settings, *, transcriber: Transcriber, publisher: Publisher | None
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
                directory, settings=settings, transcriber=transcriber, publisher=publisher
            )
        except Exception:
            failures += 1
            logger.exception("Échec de la session %s, retentée au prochain passage", directory.name)
    return failures
