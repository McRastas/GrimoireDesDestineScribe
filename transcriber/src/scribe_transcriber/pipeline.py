"""Enchaînement complet pour une session : audio → texte → Markdown → Discord.

C'est le chef d'orchestre du passage de nuit. Il ne fait presque rien lui-même : il
appelle chaque paquet, dans l'ordre.

1. ``storage``       : lire la session et appliquer les derniers choix des joueurs ;
2. ``audio``         : lire les fichiers, mettre le volume de chacun à niveau, détecter
                       la voix ;
3. ``transcription`` : faire tourner Whisper, lot par lot, mot par mot ;
4. ``chronicle``     : remettre les mots dans l'ordre, découper en interventions, calculer
                       les chevauchements, contrôler, mettre en page ;
5. ``narration``     : si un modèle de langage local est configuré, écrire le récit, qui
                       est publié à la place de la transcription ;
6. ``chronicle``     : publier sur Discord, en un message ou dans un fil ;
7. ``storage``       : marquer la session publiée, conserver ou supprimer l'audio.
"""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .audio import (
    TARGET_DBFS,
    ActivityDetector,
    AudioLoader,
    LevelingLoader,
    SileroActivityDetector,
    load_audio,
)
from .chronicle import (
    RAW_FORMAT,
    Publication,
    Publisher,
    build_utterances,
    check_quality,
    find_overlaps,
    raw_transcript,
    render_markdown,
    render_summary,
    segment_interventions,
    speech_by_speaker,
    split_messages,
    thread_title,
    transcript_filename,
    unrecognized_speech,
)
from .config import Settings
from .models import AudioSegment, SessionInfo, TimedText, Utterance, Word
from .narration import LanguageModel, LocalModel, NarrationError, render_story, write_story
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
    publication_path,
    purge_audio,
    purge_refused_audio,
    raw_transcript_path,
    story_path,
    transcript_path,
    write_raw_transcript,
    write_text_atomic,
    write_transcript,
)
from .transcription import Transcriber, clean_raw_pieces, short_name, transcribe_segments

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SessionResult:
    session_id: str
    transcript: Path
    published: bool
    story: Path | None = None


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


@dataclass(frozen=True, slots=True)
class Chronicle:
    """Ce que produit la transcription d'une session, avant d'être écrit."""

    markdown: str
    """La chronique, telle qu'elle sera publiée."""

    raw: dict[str, Any]
    """La transcription brute (voir chronicle/raw.py), jamais publiée."""

    interventions: list[Utterance]
    """Les interventions de la chronique, dans l'ordre (point de départ du récit)."""


def render_chronicle(
    session: SessionInfo,
    settings: Settings,
    transcriber: Transcriber,
    audio_loader: AudioLoader = load_audio,
    activity_detector: ActivityDetector | None = None,
    *,
    raw_file: str | None = None,
) -> Chronicle:
    """Transcrit tout l'audio d'une session, puis assemble la chronique.

    N'écrit rien : le passage de nuit range le résultat à côté de la session
    (``build_transcript``), un essai dans ``data/essais/`` (commande ``scribe-essai``).
    Sans détecteur donné, celui de faster-whisper est utilisé si SCRIBE_DETECT_SPEECH
    l'autorise. ``raw_file`` : nom de la transcription brute, rappelé dans l'en-tête.
    """
    segments = list_segments(session)
    logger.info("Session %s : %d prises de parole à transcrire", session.session_id, len(segments))
    if activity_detector is None and settings.detect_speech:
        activity_detector = SileroActivityDetector()
    leveler = LevelingLoader(audio_loader) if settings.normalize_volume else None
    transcription = transcribe_segments(
        segments,
        transcriber,
        audio_loader=leveler or audio_loader,
        activity_detector=activity_detector,
    )
    if leveler is not None:
        _log_levels(session, leveler.levels_by_speaker())

    # Mots sur l'horloge commune, voix sans texte, puis découpage en interventions
    utterances = build_utterances(session, transcription.pieces)
    unrecognized = (
        unrecognized_speech(session, transcription.speech, transcription.pieces)
        if transcription.speech is not None
        else []
    )
    interventions = segment_interventions(
        [*utterances, *unrecognized], max_pause=settings.merge_gap
    )
    speech = speech_by_speaker(transcription.speech) if transcription.speech is not None else None
    overlaps = find_overlaps(interventions, speech)

    tz = settings.timezone
    quality = check_quality(
        session,
        segments,
        transcription.pieces,
        transcription.speech,
        transcription.unreadable,
        utterances,
        interventions,
        overlaps,
        tz,
        invented=transcription.invented,
        repeated_words=transcription.repeated_words,
        glued_words=transcription.glued_words,
    )
    for alert in quality.alerts:
        logger.warning("Session %s, contrôle qualité : %s", session.session_id, alert)

    model = short_name(settings.whisper_model)
    markdown = render_markdown(
        session,
        interventions,
        tz,
        block_minutes=settings.block_minutes,
        model=model,
        language=settings.language,
        overlaps=overlaps,
        speech_detected=speech is not None,
        raw_file=raw_file,
        quality=quality,
    )
    raw = raw_transcript(
        session,
        segments,
        transcription.raw,
        transcription.speech,
        transcription.unreadable,
        tz,
        model=model,
        language=settings.language,
        durations=transcription.durations,
    )
    return Chronicle(markdown, raw, interventions)


def interventions_from_raw(
    session: SessionInfo,
    content: Mapping[str, Any],
    *,
    merge_gap: timedelta,
    exclude: frozenset[str] = frozenset(),
) -> list[Utterance]:
    """Les interventions d'une session, refaites depuis sa transcription brute, sans Whisper.

    Les mêmes étapes que pendant la transcription (temps ramenés dans chaque prise de
    parole, inventions signalées, découpage) donnent les mêmes interventions, en un
    instant : de quoi refaire le récit la nuit suivante si le modèle n'a pas répondu, ou
    le régler avec scribe-relecture. ``exclude`` : joueurs à laisser de côté (refus).
    """
    if content.get("format") != RAW_FORMAT:
        raise ValueError("Ce fichier n'est pas une transcription brute du Scribe")
    raw: dict[AudioSegment, list[TimedText]] = {}
    durations: dict[AudioSegment, float] = {}
    speech: dict[AudioSegment, list[tuple[float, float]]] = {}
    for entry in content.get("segments", []):
        speaker = str(entry.get("speaker_id", ""))
        if not speaker or speaker in exclude:
            continue
        started = datetime.fromisoformat(entry["start"])
        segment = AudioSegment(speaker, session.directory / str(entry.get("file", "")), started)
        if entry.get("duration") is not None:
            durations[segment] = float(entry["duration"])
        raw[segment] = [_raw_piece(piece, started) for piece in entry.get("pieces", [])]
        if entry.get("speech") is not None:
            speech[segment] = [
                (_offset(start, started), _offset(end, started)) for start, end in entry["speech"]
            ]
    transcription = clean_raw_pieces(raw, durations)
    utterances = build_utterances(session, transcription.pieces)
    unrecognized = unrecognized_speech(session, speech, transcription.pieces) if speech else []
    return segment_interventions([*utterances, *unrecognized], max_pause=merge_gap)


def _offset(moment: str, started: datetime) -> float:
    return (datetime.fromisoformat(moment) - started).total_seconds()


def _raw_piece(piece: Mapping[str, Any], started: datetime) -> TimedText:
    words = tuple(
        Word(
            _offset(word["start"], started),
            _offset(word["end"], started),
            str(word.get("text", "")),
            float(word.get("probability", 1.0)),
        )
        for word in piece.get("words", [])
    )
    return TimedText(
        _offset(piece["start"], started), _offset(piece["end"], started), str(piece["text"]), words
    )


def narrate(
    session: SessionInfo,
    raw_content: Mapping[str, Any],
    settings: Settings,
    model: LanguageModel,
    *,
    exclude: frozenset[str] = frozenset(),
) -> str:
    """Le récit de la session, en Markdown, écrit par le modèle local à partir de sa
    transcription brute. Lève NarrationError si le modèle ne peut pas l'écrire."""
    if settings.narration is None:
        raise NarrationError("Aucun modèle de langage configuré (SCRIBE_NARRATION_URL)")
    interventions = interventions_from_raw(
        session, raw_content, merge_gap=settings.merge_gap, exclude=exclude
    )
    story = write_story(
        interventions,
        settings=settings.narration,
        glossary=settings.glossary,
        participants=list(session.participants.values()),
        tz=settings.timezone,
        model=model,
    )
    return render_story(story, session, settings.timezone)


def build_transcript(
    session: SessionInfo,
    settings: Settings,
    transcriber: Transcriber,
    audio_loader: AudioLoader = load_audio,
    activity_detector: ActivityDetector | None = None,
) -> Path:
    """Transcrit la session et écrit sa chronique dans son ``transcript.md``, avec la
    transcription brute à côté."""
    raw_name = raw_transcript_path(session).name
    chronicle = render_chronicle(
        session, settings, transcriber, audio_loader, activity_detector, raw_file=raw_name
    )
    write_raw_transcript(session, chronicle.raw)
    return write_transcript(session, chronicle.markdown)


def process_session(
    directory: Path,
    *,
    settings: Settings,
    transcriber: Transcriber,
    publisher: Publisher | None,
    audio_loader: AudioLoader = load_audio,
    language_model: LanguageModel | None = None,
) -> SessionResult:
    """Traite une session. ``publisher=None`` : transcription (et récit) sans publier.

    Si ``transcript.md`` existe déjà (essai précédent, ou publication échouée), il est
    réutilisé tel quel : on peut le relire et le corriger à la main avant publication,
    et on ne refait pas des heures de calcul. Supprimer le fichier force une nouvelle transcription.

    Avec un modèle de langage configuré, c'est le récit (``recit.md``) qui est publié, seul.
    Lui aussi est réutilisé s'il existe, et peut être retouché à la main. Si le modèle ne
    répond pas, rien n'est publié : la session attend le passage suivant.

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

    story = None
    if settings.narration is not None:
        story = _story_for(session, settings, language_model or LocalModel(settings.narration))
        if story is None:
            return SessionResult(session.session_id, transcript, published=False)
    if publisher is None:
        return SessionResult(session.session_id, transcript, published=False, story=story)

    publisher.publish(
        _publication(session, settings, transcript, story), progress=publication_path(session)
    )
    mark_published(session)
    _dispose_audio(session, settings)
    return SessionResult(session.session_id, transcript, published=True, story=story)


def _story_for(session: SessionInfo, settings: Settings, model: LanguageModel) -> Path | None:
    """Le récit de la session : celui déjà écrit, sinon un nouveau. ``None`` si le modèle
    n'a pas pu l'écrire (la session attend le passage suivant)."""
    path = story_path(session)
    if path.exists():
        logger.info("Session %s : récit existant réutilisé", session.session_id)
        return path
    raw_file = raw_transcript_path(session)
    if not raw_file.exists():
        logger.error(
            "Session %s : pas de transcription brute, récit impossible. Supprimer "
            "transcript.md pour tout retranscrire.",
            session.session_id,
        )
        return None
    try:
        content = json.loads(raw_file.read_text(encoding="utf-8"))
        markdown = narrate(session, content, settings, model)
    except NarrationError as exc:
        logger.error(
            "Session %s : récit impossible, nouvel essai au prochain passage : %s",
            session.session_id,
            exc,
        )
        return None
    write_text_atomic(path, markdown)
    logger.info("Session %s : récit écrit dans %s", session.session_id, path)
    return path


def _publication(
    session: SessionInfo, settings: Settings, transcript: Path, story: Path | None
) -> Publication:
    """Le récit, découpé en messages pour le fil ; sans récit, la transcription en pièce
    jointe d'un message court (trop longue pour être publiée message par message)."""
    tz = settings.timezone
    title = thread_title(session, tz)
    filename = transcript_filename(session, tz)
    if story is None:
        return Publication(title, render_summary(session, tz), transcript, filename)
    first, *followups = split_messages(story.read_text(encoding="utf-8"))
    return Publication(title, first, story, filename, tuple(followups))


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
    language_model: LanguageModel | None = None,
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
                language_model=language_model,
            )
        except Exception:
            failures += 1
            logger.exception("Échec de la session %s, retentée au prochain passage", directory.name)
    return failures
