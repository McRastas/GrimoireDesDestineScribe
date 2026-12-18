import argparse
from pathlib import Path

import pytest

from scribe_transcriber.benchmark import (
    BenchmarkResult,
    _short_name,
    _worker_command,
    format_table,
    normalize_words,
    word_error_rate,
)


def test_normalize_ignores_case_and_punctuation() -> None:
    assert normalize_words("Bonjour, Gaëtan ! L'épée est là.") == [
        "bonjour",
        "gaëtan",
        "l",
        "épée",
        "est",
        "là",
    ]


@pytest.mark.parametrize(
    ("reference", "hypothesis", "expected"),
    [
        ("vous entrez dans la taverne", "Vous entrez dans la taverne.", 0.0),
        ("vous entrez dans la taverne", "vous entrez dans une taverne", 0.2),  # 1 remplacé
        ("vous entrez dans la taverne", "vous entrez la taverne", 0.2),  # 1 manquant
        ("vous entrez dans la taverne", "vous entrez dans la grande taverne", 0.2),  # 1 en trop
        ("un deux", "", 1.0),
        ("", "", 0.0),
    ],
)
def test_word_error_rate(reference: str, hypothesis: str, expected: float) -> None:
    assert word_error_rate(reference, hypothesis) == pytest.approx(expected)


def test_short_name() -> None:
    assert _short_name("small") == "small"
    assert _short_name("/models/fr-dec4/ctranslate2") == "fr-dec4"
    assert _short_name("/models/mon-modele") == "mon-modele"


def test_table_is_sorted_by_error_rate() -> None:
    reference = "vous entrez dans la taverne"
    results = [
        BenchmarkResult("small", 60, 900, "vous entrez dans une taverne"),
        BenchmarkResult("large-v3-turbo", 120, 2000, "Vous entrez dans la taverne."),
    ]
    table = format_table(results, audio_seconds=120, reference=reference)
    rows = [line for line in table.splitlines() if line.startswith(("small", "large"))]
    assert rows[0].startswith("large-v3-turbo")
    assert "0.0%" in rows[0]
    assert "0.50x" in rows[1]  # 60 s de calcul pour 120 s d'audio


def test_worker_command_keeps_the_source() -> None:
    args = argparse.Namespace(session="s1", audio=None, reference=Path("/data/t.txt"))
    command = _worker_command(args, "small")
    assert command[-8:] == [
        "--session",
        "s1",
        "--reference",
        "/data/t.txt",
        "--models",
        "small",
        "--worker",
        "small",
    ]
