"""Enchaînement complet pour une session : audio → texte → Markdown → Discord.

C'est le chef d'orchestre du passage de nuit. Il ne fait presque rien lui-même : il
appelle chaque paquet, dans l'ordre.

1. ``storage``       : lire la session et appliquer les derniers choix des joueurs ;
2. ``audio``         : lire les fichiers et mettre le volume de chacun à niveau ;
3. ``transcription`` : faire tourner Whisper, lot par lot ;
4. ``chronicle``     : remettre les répliques dans l'ordre, mettre en page, publier ;
5. ``storage``       : marquer la session publiée, conserver ou supprimer l'audio.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

from .audio import TARGET_DBFS, AudioLoader, LevelingLoader, load_audio
from .chronicle import (
    Publisher,
    build_utterances,
    merge_consecutive,
    render_markdown,
    render_summary,
    transcript_filename,
)
from .config import Settings
from .models import SessionInfo
from .storage import (
    apply_latest_choices,
    archive_session,
    audio_users_to_keep,
    find_pending_sessions,
    has_audio,
    list_segments,
    load_consents,
    load_session,
    mark_published,
    purge_audio,
    purge_refused_audio,
    transcript_path,
    write_transcript,
)
from .transcription import Transcriber, short_name, transcribe_segments

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SessionResult:
    session_id: str
    transcript: Path
    published: bool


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


def render_chronicle(
    session: SessionInfo,
    settings: Settings,
    transcriber: Transcriber,
    audio_loader: AudioLoader = load_audio,
) -> str:
    """Chronique Markdown d'une session : transcrit tout son audio et met en page.

    N'écrit rien : le passage de nuit range le résultat dans ``transcript.md``
    (``build_transcript``), un essai dans ``data/essais/`` (commande ``scribe-essai``).
    """
    segments = list_segments(session)
    logger.info("Session %s : %d prises de parole à transcrire", session.session_id, len(segments))
    leveler = LevelingLoader(audio_loader) if settings.normalize_volume else None
    transcribed = transcribe_segments(segments, transcriber, audio_loader=leveler or audio_loader)
    if leveler is not None:
        _log_levels(session, leveler.levels_by_speaker())
    utterances = merge_consecutive(build_utterances(session, transcribed), settings.merge_gap)
    return render_markdown(
        session,
        utterances,
        settings.timezone,
        block_minutes=settings.block_minutes,
        model=short_name(settings.whisper_model),
        language=settings.language,
    )


def build_transcript(
    session: SessionInfo,
    settings: Settings,
    transcriber: Transcriber,
    audio_loader: AudioLoader = load_audio,
) -> Path:
    """Transcrit la session et écrit sa chronique dans son ``transcript.md``."""
    markdown = render_chronicle(session, settings, transcriber, audio_loader)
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

    Les derniers choix des joueurs s'appliquent avant de transcrire, puis une seconde fois
    juste avant de publier : la transcription dure des heures, et un joueur qui se rétracte
    entre-temps est retiré, quitte à refaire la chronique sans lui (voir storage/consents.py).
    """
    session = apply_latest_choices(load_session(directory), load_consents(settings.data_dir))
    transcript = _transcript_for(session, settings, transcriber, audio_loader)

    if publisher is not None and transcript is not None:
        latest = apply_latest_choices(session, load_consents(settings.data_dir))
        if latest is not session:
            session = latest
            transcript = _transcript_for(session, settings, transcriber, audio_loader)

    if transcript is None:
        # Tous les joueurs se sont rétractés : rien à publier, la session ne reste pas en attente
        if publisher is not None:
            mark_published(session)
        return SessionResult(session.session_id, transcript_path(session), published=False)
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


def _transcript_for(
    session: SessionInfo,
    settings: Settings,
    transcriber: Transcriber,
    audio_loader: AudioLoader,
) -> Path | None:
    """La transcription de la session : celle déjà écrite, sinon une nouvelle.
    ``None`` s'il ne reste personne à retranscrire."""
    transcript = transcript_path(session)
    if transcript.exists():
        logger.info("Session %s : transcription existante réutilisée", session.session_id)
        return transcript
    if not has_audio(session.directory):
        logger.info(
            "Session %s : plus personne à retranscrire, tous les joueurs se sont rétractés",
            session.session_id,
        )
        return None
    transcript = build_transcript(session, settings, transcriber, audio_loader)
    logger.info("Session %s : transcription écrite dans %s", session.session_id, transcript)
    return transcript


def _dispose_audio(session: SessionInfo, settings: Settings) -> None:
    """Après publication : conserver dans enregistrements/ l'audio des joueurs qui l'ont
    accepté, si c'était demandé au lancement de l'écoute ; sinon le laisser en place
    (SCRIBE_KEEP_AUDIO) ou le supprimer."""
    if session.keep_audio and audio_users_to_keep(session):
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
        return
    if session.keep_audio:
        logger.info(
            "Session %s : aucun joueur n'a accepté qu'on garde son audio", session.session_id
        )
    if not settings.keep_audio:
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

    Avant tout, l'audio conservé des joueurs qui refusent désormais d'être enregistrés est
    supprimé (voir ``purge_refused_audio``).
    """
    removed = purge_refused_audio(settings.data_dir, load_consents(settings.data_dir))
    if removed:
        logger.info(
            "Audio conservé supprimé pour %d joueur(s) qui refusent désormais d'être enregistrés",
            len({path.name for path in removed}),
        )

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
