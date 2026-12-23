"""Banc d'essai : compare plusieurs modèles Whisper sur un même enregistrement.

On lit à voix haute un texte connu, on l'enregistre (idéalement par le Scribe, dans
Discord, pour avoir la vraie qualité audio), puis on compare ce que chaque modèle en a
compris : temps de calcul, mémoire maximale et taux d'erreur par mot (proportion de mots à
corriger pour retrouver le texte lu : 0 % = parfait).

Ce fichier contient les mesures ; la commande ``scribe-benchmark``, qui lance chaque
modèle dans un processus séparé, est dans ``commands/benchmark.py``.
"""

import resource
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from ..audio import LevelingLoader, load_audio
from ..config import Settings
from ..models import AudioSegment
from ..storage import (
    PUBLISHED_MARKER,
    archives_root,
    find_session_dir,
    has_audio,
    list_segments,
    load_session,
    sessions_root,
)
from ..transcription import WhisperTranscriber, transcribe_segments
from .metrics import normalize_words, word_error_rate
from .vote import vote


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    model: str
    seconds: float
    peak_mb: float
    text: str


def check_source(
    settings: Settings, session: str | None, audio: Path | None, reference: Path
) -> str | None:
    """Message d'erreur lisible si une entrée manque, sinon None."""
    if not reference.is_file():
        return f"Texte de référence introuvable : {reference}"
    if audio is not None:
        return None if audio.is_file() else f"Fichier audio introuvable : {audio}"
    directory = find_session_dir(settings.data_dir, session) if session else None
    if directory is not None:
        if has_audio(directory):
            return None
        hint = (
            " : elle a été publiée, et son audio supprimé (SCRIBE_KEEP_AUDIO=false)"
            if (directory / PUBLISHED_MARKER).exists()
            else ""
        )
        return f"La session {session} ne contient aucun fichier audio{hint}."
    listing = []
    for label, root in (
        ("sessions", sessions_root(settings.data_dir)),
        ("enregistrements", archives_root(settings.data_dir)),
    ):
        names = sorted(p.name for p in root.glob("*") if (p / "session.json").is_file())
        listing += [f"  {name}  ({label})" for name in names]
    return f"Session introuvable : {session}\nSessions disponibles :\n" + (
        "\n".join(listing) or "  (aucune)"
    )


def segments_for(settings: Settings, session: str | None, audio: Path | None) -> list[AudioSegment]:
    if audio is not None:
        return [AudioSegment("lecture", audio, datetime.now(UTC))]
    directory = find_session_dir(settings.data_dir, session) if session else None
    assert directory is not None  # vérifié par check_source
    return list_segments(load_session(directory))


def run_one_model(model: str, segments: list[AudioSegment], settings: Settings) -> BenchmarkResult:
    """Exécuté dans le processus enfant : transcrit tout, mesure, renvoie le texte."""
    transcriber = WhisperTranscriber.from_settings(replace(settings, whisper_model=model))
    # Mêmes conditions que la transcription de nuit, y compris la mise à niveau du volume
    loader = LevelingLoader(load_audio) if settings.normalize_volume else load_audio
    started = time.monotonic()
    transcribed = transcribe_segments(segments, transcriber, audio_loader=loader)
    seconds = time.monotonic() - started
    # Ordre chronologique : prises de parole, puis phrases à l'intérieur de chacune
    ordered = sorted(transcribed, key=lambda item: item[0].started_at)
    text = " ".join(piece.text for _segment, pieces in ordered for piece in pieces)
    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux : en Ko
    return BenchmarkResult(model, seconds, peak_mb, text)


def short_name(model: str) -> str:
    """« /models/fr-dec4/ctranslate2 » → « fr-dec4 » pour un tableau lisible."""
    path = Path(model)
    if len(path.parts) > 1:
        return path.parent.name if path.name == "ctranslate2" else path.name
    return model


def format_table(results: Sequence[BenchmarkResult], audio_seconds: float, reference: str) -> str:
    lines = [
        f"Audio : {audio_seconds:.0f} s, référence : {len(normalize_words(reference))} mots",
        "",
        f"{'Modèle':<28} {'Calcul':>8} {'Calcul/audio':>13} {'Mémoire':>9} {'Erreurs':>8}",
    ]
    for r in sorted(results, key=lambda r: word_error_rate(reference, r.text)):
        ratio = r.seconds / audio_seconds if audio_seconds else 0.0
        wer = word_error_rate(reference, r.text)
        lines.append(
            f"{short_name(r.model):<28} {r.seconds:>7.0f}s {ratio:>12.2f}x "
            f"{r.peak_mb:>7.0f}Mo {wer:>7.1%}"
        )
    lines += [
        "",
        "Calcul/audio : 0,50x = 1 h d'audio transcrite en 30 min.",
        "Erreurs : proportion de mots à corriger (0 % = parfait).",
    ]
    return "\n".join(lines)


def vote_result(results: Sequence[BenchmarkResult]) -> BenchmarkResult:
    """Ligne « vote » : le premier modèle de --models tranche les égalités. Son temps de
    calcul est la somme de ceux des modèles, puisqu'il faut tous les faire tourner."""
    return BenchmarkResult(
        model=f"vote ({len(results)} modèles)",
        seconds=sum(r.seconds for r in results),
        peak_mb=max(r.peak_mb for r in results),
        text=vote([r.text for r in results]),
    )
