"""Banc d'essai : compare plusieurs modèles Whisper sur un même enregistrement.

On lit à voix haute un texte connu, on l'enregistre (idéalement par le Scribe, dans
Discord, pour avoir la vraie qualité audio), puis :

    python -m scribe_transcriber.benchmark --reference /data/texte.txt \\
        --session <dossier de session> --models small large-v3-turbo

Pour chaque modèle : temps de calcul, mémoire maximale et taux d'erreur par mot
(proportion de mots à corriger pour retrouver le texte lu : 0 % = parfait).

Chaque modèle tourne dans un processus séparé : la mémoire mesurée est la sienne,
et elle est entièrement rendue au système avant le modèle suivant.
"""

import argparse
import json
import logging
import re
import resource
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from .config import ConfigError, Settings
from .loudness import LevelingLoader
from .models import AudioSegment
from .pipeline import transcribe_segments
from .storage import PUBLISHED_MARKER, list_segments, load_session, sessions_root
from .transcribe import SAMPLE_RATE, WhisperTranscriber, load_audio

logger = logging.getLogger("scribe_transcriber.benchmark")

_WORDS = re.compile(r"\w+")


def normalize_words(text: str) -> list[str]:
    """Mots en minuscules, sans ponctuation : la comparaison porte sur ce qui a été dit."""
    return _WORDS.findall(text.lower())


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Distance d'édition en mots (insertions, suppressions, substitutions) divisée par
    le nombre de mots de la référence. Calcul classique par programmation dynamique."""
    ref, hyp = normalize_words(reference), normalize_words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    previous = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, start=1):
        current = [i] + [0] * len(hyp)
        for j, hyp_word in enumerate(hyp, start=1):
            current[j] = min(
                previous[j] + 1,  # mot de la référence absent de la transcription
                current[j - 1] + 1,  # mot en trop dans la transcription
                previous[j - 1] + (ref_word != hyp_word),  # mot remplacé (ou identique)
            )
        previous = current
    return previous[-1] / len(ref)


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
    root = sessions_root(settings.data_dir)
    if session and (root / session / "session.json").is_file():
        if any((root / session).glob("audio/*/*.ogg")):
            return None
        hint = (
            " : elle a été publiée, et son audio supprimé (SCRIBE_KEEP_AUDIO=false)"
            if (root / session / PUBLISHED_MARKER).exists()
            else ""
        )
        return f"La session {session} ne contient aucun fichier audio{hint}."
    available = sorted(p.name for p in root.glob("*") if (p / "session.json").is_file())
    listing = "\n".join(f"  {name}" for name in available) or "  (aucune)"
    return f"Session introuvable : {session}\nSessions disponibles :\n{listing}"


def segments_for(settings: Settings, session: str | None, audio: Path | None) -> list[AudioSegment]:
    if audio is not None:
        return [AudioSegment("lecture", audio, datetime.now(UTC))]
    assert session is not None
    return list_segments(load_session(sessions_root(settings.data_dir) / session))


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


def _short_name(model: str) -> str:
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
            f"{_short_name(r.model):<28} {r.seconds:>7.0f}s {ratio:>12.2f}x "
            f"{r.peak_mb:>7.0f}Mo {wer:>7.1%}"
        )
    lines += [
        "",
        "Calcul/audio : 0,50x = 1 h d'audio transcrite en 30 min.",
        "Erreurs : proportion de mots à corriger (0 % = parfait).",
    ]
    return "\n".join(lines)


def _worker_command(args: argparse.Namespace, model: str) -> list[str]:
    """Même commande, réduite à un seul modèle, en mode processus enfant."""
    command = [sys.executable, "-m", "scribe_transcriber.benchmark"]
    command += ["--session", args.session] if args.session else ["--audio", str(args.audio)]
    command += ["--reference", str(args.reference), "--models", model, "--worker", model]
    return command


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m scribe_transcriber.benchmark",
        description="Compare plusieurs modèles Whisper sur un enregistrement d'un texte connu.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--session", help="dossier de session enregistrée par le Scribe")
    source.add_argument("--audio", type=Path, help="fichier audio (mémo vocal, etc.)")
    parser.add_argument("--reference", type=Path, required=True, help="texte lu, en .txt")
    parser.add_argument("--models", nargs="+", required=True, help="noms ou chemins de modèles")
    parser.add_argument("--worker", help=argparse.SUPPRESS)  # usage interne : un seul modèle
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    for noisy in ("httpx", "httpx2", "httpcore", "huggingface_hub", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    try:
        settings = Settings.from_env()
    except ConfigError as exc:
        logger.error("Configuration invalide : %s", exc)
        return 2
    problem = check_source(settings, args.session, args.audio, args.reference)
    if problem:
        logger.error(problem)
        return 2
    segments = segments_for(settings, args.session, args.audio)

    if args.worker:
        # Processus enfant : le résultat part en JSON sur la sortie standard,
        # les journaux (progression) sur la sortie d'erreur, affichée en direct
        print(json.dumps(asdict(run_one_model(args.worker, segments, settings))))
        return 0

    reference = args.reference.read_text(encoding="utf-8")
    audio_seconds = sum(len(load_audio(s.path)) for s in segments) / SAMPLE_RATE
    results: list[BenchmarkResult] = []

    for model in args.models:
        logger.info("Modèle %s…", model)
        completed = subprocess.run(
            _worker_command(args, model), stdout=subprocess.PIPE, text=True, check=False
        )
        if completed.returncode != 0:
            logger.error("Échec de %s (voir les messages ci-dessus), modèle suivant.", model)
            continue
        result = BenchmarkResult(**json.loads(completed.stdout.strip().splitlines()[-1]))
        results.append(result)
        output = settings.data_dir / f"benchmark-{_short_name(model)}.txt"
        output.write_text(result.text + "\n", encoding="utf-8")
        logger.info(
            "%s : %.0f s, %.0f Mo, %.1f %% d'erreurs (texte dans %s)",
            model,
            result.seconds,
            result.peak_mb,
            100 * word_error_rate(reference, result.text),
            output,
        )

    print()
    print(format_table(results, audio_seconds, reference))
    return 0 if results else 1


if __name__ == "__main__":
    raise SystemExit(main())
