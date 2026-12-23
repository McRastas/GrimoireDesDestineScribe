import pytest

from scribe_transcriber.transcription.cleanup import (
    clean_text,
    collapse_repetitions,
    is_hallucination,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Euh, j'attaque le gobelin.", "J'attaque le gobelin."),
        ("Je lance, euh... un sort de feu.", "Je lance, un sort de feu."),
        ("Hmmm   je sais pas", "Je sais pas"),
        ("Euh.", ""),
        ("  On entre dans la taverne.  ", "On entre dans la taverne."),
    ],
)
def test_clean_text(raw: str, expected: str) -> None:
    assert clean_text(raw) == expected


def test_filler_inside_a_word_is_kept() -> None:
    # « heure » commence par « heu » : il ne faut pas le couper
    assert clean_text("Quelle heure est-il ?") == "Quelle heure est-il ?"


@pytest.mark.parametrize(
    "text",
    [
        "Sous-titres réalisés par la communauté d'Amara.org",
        "Merci d'avoir regardé cette vidéo !",
        "Sous-titrage ST' 501",
    ],
)
def test_known_hallucinations_are_dropped(text: str) -> None:
    assert is_hallucination(text)
    assert clean_text(text) == ""


def test_normal_thanks_is_kept() -> None:
    assert clean_text("Merci !") == "Merci !"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "Je ne sais pas. Je ne sais pas. Je ne sais pas. Je ne sais pas. Je ne sais pas.",
            "Je ne sais pas.",
        ),
        (
            "Il ouvre la porte, et puis et puis et puis et puis et puis il entre.",
            "Il ouvre la porte, et puis il entre.",
        ),
    ],
)
def test_whisper_loops_are_collapsed(raw: str, expected: str) -> None:
    assert collapse_repetitions(raw) == expected


def test_natural_repetition_is_kept() -> None:
    # Trois fois, c'est encore de l'oral normal
    text = "Non, non, non, pas question."
    assert collapse_repetitions(text) == text
