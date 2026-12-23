import argparse
from collections.abc import Callable
from pathlib import Path

import pytest

from scribe_transcriber.bench import (
    BenchmarkResult,
    check_source,
    format_table,
    normalize_words,
    word_error_rate,
)
from scribe_transcriber.bench.benchmark import short_name
from scribe_transcriber.commands.benchmark import _worker_command
from scribe_transcriber.config import Settings
from scribe_transcriber.storage import load_session, mark_published, purge_audio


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


def testshort_name() -> None:
    assert short_name("small") == "small"
    assert short_name("/models/fr-dec4/ctranslate2") == "fr-dec4"
    assert short_name("/models/mon-modele") == "mon-modele"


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


def test_unknown_session_lists_available_ones(
    tmp_path: Path, settings: Settings, make_session: Callable[..., Path]
) -> None:
    make_session("2026-12-18_20-07-12_42")
    reference = tmp_path / "texte.txt"
    reference.write_text("Bonjour.", encoding="utf-8")

    message = check_source(settings, "NOM_DE_LA_SESSION", None, reference)

    assert message is not None
    assert "Session introuvable : NOM_DE_LA_SESSION" in message
    assert "2026-12-18_20-07-12_42" in message
    assert check_source(settings, "2026-12-18_20-07-12_42", None, reference) is None


def test_published_session_without_audio_is_explained(
    tmp_path: Path, settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session("2026-12-18_20-07-12_42")
    purge_audio(load_session(directory))
    mark_published(load_session(directory))
    reference = tmp_path / "texte.txt"
    reference.write_text("Bonjour.", encoding="utf-8")

    message = check_source(settings, "2026-12-18_20-07-12_42", None, reference)

    assert message is not None
    assert "aucun fichier audio" in message
    assert "publiée" in message


def test_missing_reference_is_reported(tmp_path: Path, settings: Settings) -> None:
    message = check_source(settings, "s", None, tmp_path / "absent.txt")
    assert message is not None
    assert "Texte de référence introuvable" in message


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
