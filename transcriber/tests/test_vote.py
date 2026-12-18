from pathlib import Path

import pytest

from scribe_transcriber.benchmark import BenchmarkResult, vote_result
from scribe_transcriber.metrics import align_words, word_error_rate
from scribe_transcriber.vote import main, vote


def test_alignment_pairs_words_up() -> None:
    assert align_words(["le", "chat", "dort"], ["le", "gros", "chat"]) == [
        ("le", "le"),
        (None, "gros"),
        ("chat", "chat"),
        ("dort", None),
    ]


def test_alignment_rejects_huge_texts() -> None:
    with pytest.raises(ValueError, match="trop longs"):
        align_words(["a"] * 6000, ["b"] * 6000)


@pytest.mark.parametrize(
    ("hypotheses", "expected"),
    [
        # Chaque modèle fait une erreur différente : le vote les corrige toutes
        (
            ["le chat noir dort", "le chat soir dort", "les chat noir dors"],
            "le chat noir dort",
        ),
        # Le pivot se trompe, les deux autres sont d'accord : la majorité l'emporte
        (["les chat noir", "le chat noir", "le chat noir"], "le chat noir"),
        # Mot en trop chez le pivot seulement : retiré
        (["le gros chat", "le chat", "le chat"], "le chat"),
        # Mot manquant chez le pivot, entendu par les deux autres : ajouté
        (["le chat", "le petit chat", "le petit chat"], "le petit chat"),
        # Mot ajouté par un seul modèle : ignoré
        (["le chat", "le petit chat", "le chat"], "le chat"),
        # Tous en désaccord : le pivot tranche
        (["Vanitas", "vanité", "van italie"], "vanitas"),
        # Deux modèles seulement : en cas d'égalité, le pivot l'emporte
        (["le chat noir", "le chat soir"], "le chat noir"),
        # Ponctuation et majuscules ne comptent pas
        (["Le chat, noir !", "le chat noir", "LE CHAT NOIR."], "le chat noir"),
    ],
)
def test_vote(hypotheses: list[str], expected: str) -> None:
    assert vote(hypotheses) == expected


def test_vote_without_hypotheses() -> None:
    assert vote([]) == ""


def test_vote_beats_every_model_when_errors_differ() -> None:
    reference = "je me suis replongée dans mes vieux carnets de brouillon"
    hypotheses = [
        "je me suis remplongé dans mes vieux carnets de brouillon",
        "je me suis replongée dans ma vieux carnet de brouillon",
        "je me suis replongée dans mes vieux carnets de bruyon",
    ]
    voted = vote(hypotheses)
    assert word_error_rate(reference, voted) == 0.0
    assert all(word_error_rate(reference, h) > 0 for h in hypotheses)


def test_benchmark_vote_row_adds_up_costs() -> None:
    results = [
        BenchmarkResult("large-v3-turbo", 71, 1671, "le chat noir dort"),
        BenchmarkResult("fr", 74, 1592, "le chat soir dort"),
        BenchmarkResult("small", 39, 825, "les chat noir dors"),
    ]
    row = vote_result(results)
    assert row.model == "vote (3 modèles)"
    assert row.seconds == 184
    assert row.peak_mb == 1671
    assert row.text == "le chat noir dort"


def test_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "ref.txt").write_text("le chat noir dort", encoding="utf-8")
    files = []
    for name, text in [
        ("turbo", "le chat noir dors"),
        ("fr", "le chat soir dort"),
        ("small", "les chat noir dort"),
    ]:
        path = tmp_path / f"{name}.txt"
        path.write_text(text, encoding="utf-8")
        files.append(str(path))
    output = tmp_path / "vote.txt"

    assert main(["--reference", str(tmp_path / "ref.txt"), *files, "--output", str(output)]) == 0

    printed = capsys.readouterr().out
    first_row = printed.splitlines()[2]
    assert first_row.startswith("vote (3 modèles)")
    assert "0.0%" in first_row
    assert output.read_text(encoding="utf-8").strip() == "le chat noir dort"
