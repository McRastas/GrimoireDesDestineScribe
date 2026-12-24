"""Transcription de toutes les prises de parole d'une session, lot par lot.

Fait le lien entre l'audio (``audio.batching`` colle les prises de parole d'un joueur en
lots) et Whisper (``whisper``). Chaque mot reconnu est ensuite rendu à la prise de parole
d'où il vient : une phrase de Whisper peut déborder d'un enregistrement sur le suivant,
collés dans le même lot alors qu'ils ont pu avoir lieu à des minutes d'écart. Rattacher
la phrase entière au premier daterait faux tous les mots du second.

Sur chaque lot, un détecteur de voix (``audio.activity``) note aussi les moments où le
joueur parle vraiment : ils servent à calculer les chevauchements et à repérer de la voix
sans texte. Utilisé par le passage de nuit et par le banc d'essai.
"""

import logging
import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from ..audio import ActivityDetector, AudioLoader, Batch, Placement, build_batches, load_audio
from ..models import AudioSegment, TimedText, Word
from ..text import attaches_to_previous, join_words
from .cleanup import collapse_repeated_words, collapse_text_loops, is_hallucination, split_glued
from .whisper import ModelLoadError, Transcriber

logger = logging.getLogger(__name__)


class TranscriptionFailedError(RuntimeError):
    """Aucun lot n'a pu être transcrit : la session reste en attente plutôt que d'être
    publiée vide (et son audio supprimé)."""


# Une ligne de progression au plus toutes les 30 secondes, et toujours à la fin :
# assez pour savoir que ça avance, sans noyer les journaux d'une session de 3 heures
_PROGRESS_INTERVAL_S = 30.0

# Moment de parole : (début, fin) en secondes depuis le début de la prise de parole
Speech = list[tuple[float, float]]


@dataclass(slots=True)
class Transcription:
    """Tout ce que la transcription d'une session a produit."""

    pieces: list[tuple[AudioSegment, list[TimedText]]] = field(default_factory=list)
    """Texte reconnu, rattaché à sa prise de parole, avec des temps relatifs à celle-ci.
    Les inventions de Whisper y restent, signalées (``invented``, ``notes``)."""

    raw: dict[AudioSegment, list[TimedText]] = field(default_factory=dict)
    """La même chose, telle que Whisper l'a produite : aucun traitement (transcription brute).
    Les temps y restent ceux de Whisper, même quand il plaçait un mot hors de la prise de
    parole ; ``pieces`` les ramène à l'intérieur."""

    speech: dict[AudioSegment, Speech] | None = None
    """Voix détectée dans chaque prise de parole. ``None`` : pas de détection (banc d'essai,
    ou détecteur indisponible) ; une prise de parole absente : détection en échec."""

    unreadable: list[AudioSegment] = field(default_factory=list)
    """Prises de parole perdues : fichier illisible, ou lot que Whisper n'a pas pu traiter."""

    invented: int = 0
    """Phrases signalées comme inventées par Whisper (sous-titres sur du silence)."""

    repeated_words: int = 0
    """Mots retirés parce que répétés en boucle par Whisper (une note le signale)."""

    glued_words: int = 0
    """Espaces rétablis entre deux mots que Whisper avait collés (« dansDans »)."""

    durations: dict[AudioSegment, float] = field(default_factory=dict)
    """Durée de chaque prise de parole, en secondes (notée dans la transcription brute)."""


def _format_elapsed(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes} min {secs:02d} s" if minutes else f"{secs} s"


def transcribe_segments(
    segments: list[AudioSegment],
    transcriber: Transcriber,
    *,
    audio_loader: AudioLoader = load_audio,
    activity_detector: ActivityDetector | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Transcription:
    """Transcrit les prises de parole par lots (voir audio/batching.py), puis rattache chaque
    mot à sa prise de parole d'origine, avec des temps relatifs à celle-ci.

    Un fichier ou un lot illisible est ignoré sans perdre toute la session (il est noté
    dans ``unreadable``). En revanche, un modèle impossible à charger, ou une session dont
    aucun lot ne passe, lève une erreur : mieux vaut réessayer la nuit suivante que publier
    une chronique vide. ``audio_loader``, ``activity_detector`` et ``clock`` sont
    injectables pour les tests.
    """
    result = Transcription(speech={} if activity_detector is not None else None)
    by_segment: dict[AudioSegment, list[TimedText]] = {}
    placed: set[AudioSegment] = set()
    done = reported = batches = failed = 0
    started = last_report = clock()

    for batch in build_batches(segments, audio_loader):
        batches += 1
        placed.update(placement.segment for placement in batch.placements)
        result.durations.update((p.segment, p.duration) for p in batch.placements)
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
            result.unreadable += [placement.segment for placement in batch.placements]
            pieces = []

        for piece in pieces:
            for placement, part in _split_by_placement(piece, batch):
                # La transcription brute garde les temps de Whisper tels quels ; la
                # chronique les ramène à l'intérieur de la prise de parole
                result.raw.setdefault(placement.segment, []).append(part)
                kept = _clean(_inside(part, placement), result)
                by_segment.setdefault(placement.segment, []).append(kept)

        if result.speech is not None and activity_detector is not None:
            _detect_speech(batch, activity_detector, result.speech)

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
    # Fichiers que build_batches n'a pas pu lire : jamais placés dans un lot
    result.unreadable += [segment for segment in segments if segment not in placed]
    result.pieces = list(by_segment.items())
    return result


def clean_raw_pieces(
    raw: Mapping[AudioSegment, Sequence[TimedText]],
    durations: Mapping[AudioSegment, float],
) -> Transcription:
    """Refait, à partir de la transcription brute, ce que la transcription en avait tiré :
    temps ramenés dans chaque prise de parole, inventions signalées, boucles réduites, mots
    collés séparés. Sert à refaire le récit sans relancer Whisper (chronicle/rebuild.py).

    Sans durée connue (transcriptions brutes plus anciennes), seuls les temps négatifs
    sont ramenés au début de la prise de parole.
    """
    result = Transcription()
    for segment, parts in raw.items():
        placement = Placement(segment, 0.0, durations.get(segment, math.inf))
        kept = [_clean(_inside(part, placement), result) for part in parts]
        result.pieces.append((segment, kept))
    return result


def _clean(piece: TimedText, result: Transcription) -> TimedText:
    """Signale ce que Whisper invente (voir cleanup.py), sans rien effacer en silence :
    une phrase inventée est marquée, une boucle est réduite avec une note, deux mots
    collés retrouvent leur espace."""
    if is_hallucination(piece.text):
        result.invented += 1
        return replace(piece, invented=True)
    piece = _unglue(piece, result)
    if not piece.words:
        text, notes = collapse_text_loops(piece.text)
        return replace(piece, text=text, notes=tuple(notes)) if notes else piece
    words, notes = collapse_repeated_words(piece.words)
    if not notes:
        return piece
    result.repeated_words += len(piece.words) - len(words)
    return TimedText(words[0].start, words[-1].end, _join(words), tuple(words), notes=tuple(notes))


def _unglue(piece: TimedText, result: Transcription) -> TimedText:
    """« dansDans » → « dans Dans », dans chaque mot (voir cleanup.split_glued)."""
    if not piece.words:
        text, count = split_glued(piece.text)
        result.glued_words += count
        return replace(piece, text=text) if count else piece
    words: list[Word] = []
    total = 0
    for word in piece.words:
        text, count = split_glued(word.text)
        total += count
        words.append(replace(word, text=text) if count else word)
    if not total:
        return piece
    result.glued_words += total
    return replace(piece, text=_join(words), words=tuple(words))


def _split_by_placement(piece: TimedText, batch: Batch) -> list[tuple[Placement, TimedText]]:
    """Rend chaque mot à la prise de parole qui le contient, avec des temps relatifs à elle,
    tels que Whisper les a donnés (voir ``_inside`` pour les ramener à l'intérieur).

    Sans le détail des mots, la phrase entière va à la prise de parole où elle commence.
    """
    if not piece.words:
        placement = batch.locate(piece.start)
        return [
            (
                placement,
                TimedText(piece.start - placement.offset, piece.end - placement.offset, piece.text),
            )
        ]
    groups: list[tuple[Placement, list[Word]]] = []
    for word in piece.words:
        if groups and attaches_to_previous(word.text):
            # Un fragment (« 'aventure » après « l ») suit le mot qu'il complète
            placement = groups[-1][0]
        else:
            # Le milieu du mot décide : un mot à cheval sur une frontière reste entier
            placement = batch.locate((word.start + word.end) / 2)
        offset = placement.offset
        relative = replace(word, start=word.start - offset, end=word.end - offset)
        if groups and groups[-1][0] is placement:
            groups[-1][1].append(relative)
        else:
            groups.append((placement, [relative]))
    return [
        (placement, TimedText(words[0].start, words[-1].end, _join(words), tuple(words)))
        for placement, words in groups
        if _join(words)
    ]


def _inside(part: TimedText, placement: Placement) -> TimedText:
    """Temps ramenés à l'intérieur de la prise de parole.

    Whisper fait souvent déborder un mot de quelques centièmes dans le silence ajouté
    entre deux enregistrements : rien de grave. Mais un mot dont il plaçait le milieu dans
    ce silence est marqué ``outside`` : son heure est incertaine, la chronique le signale.
    """

    def inside(seconds: float) -> float:
        return min(max(seconds, 0.0), placement.duration)

    if not part.words:
        return replace(part, start=inside(part.start), end=inside(part.end))
    words = tuple(
        replace(
            word,
            start=inside(word.start),
            end=inside(word.end),
            outside=not 0.0 <= (word.start + word.end) / 2 <= placement.duration,
        )
        for word in part.words
    )
    return replace(part, start=words[0].start, end=words[-1].end, words=words)


def _join(words: list[Word] | tuple[Word, ...]) -> str:
    """Les mots de Whisper gardent leur espace de tête : recollés, ils redonnent la phrase
    (avec l'espace qui manquerait au premier mot d'une phrase, voir text.join_words)."""
    return join_words(word.text for word in words)


def _detect_speech(
    batch: Batch, detector: ActivityDetector, speech: dict[AudioSegment, Speech]
) -> None:
    """Voix détectée dans le lot, découpée par prise de parole (temps relatifs à chacune).
    En cas d'échec, les prises de parole du lot restent sans détection, sans bloquer."""
    try:
        regions = detector.detect(batch.samples)
    except Exception:
        logger.exception("Détection de voix impossible sur un lot de %s", batch.speaker_id)
        return
    for placement in batch.placements:
        low, high = placement.offset, placement.offset + placement.duration
        speech[placement.segment] = [
            (max(start, low) - low, min(end, high) - low)
            for start, end in regions
            if end > low and start < high
        ]


def _log_progress(done: int, total: int, elapsed: float) -> None:
    logger.info(
        "… %d / %d prises de parole transcrites (%s écoulées)",
        done,
        total,
        _format_elapsed(elapsed),
    )
