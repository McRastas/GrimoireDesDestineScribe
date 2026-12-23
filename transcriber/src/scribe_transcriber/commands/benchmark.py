"""Commande ``scribe-benchmark`` : compare plusieurs modèles Whisper sur un enregistrement.

    scribe-benchmark --reference /data/texte.txt --session <session> --models small turbo

Chaque modèle tourne dans un processus séparé (cette même commande, avec ``--worker``) :
la mémoire mesurée est la sienne, et elle est entièrement rendue au système avant le
modèle suivant. Les mesures elles-mêmes sont dans ``bench/benchmark.py``.
"""

import argparse
import json
import logging
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from ..audio import SAMPLE_RATE, load_audio
from ..bench import (
    BenchmarkResult,
    check_source,
    format_table,
    run_one_model,
    segments_for,
    vote_result,
    word_error_rate,
)
from ..config import ConfigError, Settings
from ..transcription import short_name

logger = logging.getLogger(__name__)


def _worker_command(args: argparse.Namespace, model: str) -> list[str]:
    """Même commande, réduite à un seul modèle, en mode processus enfant."""
    command = [sys.executable, "-m", "scribe_transcriber.commands.benchmark"]
    command += ["--session", args.session] if args.session else ["--audio", str(args.audio)]
    command += ["--reference", str(args.reference), "--models", model, "--worker", model]
    return command


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scribe-benchmark",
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
        output = settings.data_dir / f"benchmark-{short_name(model)}.txt"
        output.write_text(result.text + "\n", encoding="utf-8")
        logger.info(
            "%s : %.0f s, %.0f Mo, %.1f %% d'erreurs (texte dans %s)",
            model,
            result.seconds,
            result.peak_mb,
            100 * word_error_rate(reference, result.text),
            output,
        )

    if len(results) >= 3:
        results.append(vote_result(results))
        voted_path = settings.data_dir / "benchmark-vote.txt"
        voted_path.write_text(results[-1].text + "\n", encoding="utf-8")

    print()
    print(format_table(results, audio_seconds, reference))
    return 0 if results else 1


if __name__ == "__main__":
    raise SystemExit(main())
