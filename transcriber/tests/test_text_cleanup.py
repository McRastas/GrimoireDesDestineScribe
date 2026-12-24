"""Seul ce que Whisper invente est traité, et toujours signalé ; ce qui est dit reste."""

import pytest

from scribe_transcriber.models import Word
from scribe_transcriber.transcription.cleanup import (
    collapse_repeated_words,
    collapse_repetitions,
    collapse_text_loops,
    is_hallucination,
    split_glued,
)


@pytest.mark.parametrize(
    "text",
    [
        "Sous-titres réalisés par la communauté d'Amara.org",
        "Merci d'avoir regardé cette vidéo !",
        "Sous-titrage ST' 501",
    ],
)
def test_known_hallucinations_are_recognized(text: str) -> None:
    assert is_hallucination(text)


@pytest.mark.parametrize("text", ["Merci !", "Euh, j'attaque le gobelin.", "Quelle heure est-il ?"])
def test_ordinary_speech_is_not_an_hallucination(text: str) -> None:
    assert not is_hallucination(text)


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


def test_a_collapsed_loop_leaves_a_note() -> None:
    text, notes = collapse_text_loops("Je ne sais pas. " * 5)
    assert text == "Je ne sais pas."
    assert notes == ["Boucle de Whisper réduite : « Je ne sais pas. » répété 5 fois"]


def test_natural_repetition_is_kept() -> None:
    # Trois fois, c'est encore de l'oral normal
    text = "Non, non, non, pas question."
    assert collapse_repetitions(text) == text
    assert collapse_text_loops(text) == (text, [])


def words(*tokens: str) -> list[Word]:
    return [Word(float(i), i + 0.5, f" {token}") for i, token in enumerate(tokens)]


def test_word_loops_keep_the_first_occurrence_and_its_times() -> None:
    spoken = words("Il", "dit", *["je", "sais", "pas."] * 5, "Fin.")

    kept, notes = collapse_repeated_words(spoken)

    assert "".join(word.text for word in kept) == " Il dit je sais pas. Fin."
    assert kept[2] is spoken[2]  # la première occurrence garde ses horodatages
    assert notes == ["Boucle de Whisper réduite : « je sais pas. » répété 5 fois"]


def test_hesitations_and_short_repetitions_are_kept() -> None:
    spoken = words("Euh,", "non,", "non,", "non,", "non,", "euh", "attends.")
    kept, notes = collapse_repeated_words(spoken)
    assert kept == spoken  # « non » fait moins de 5 lettres : pas une boucle
    assert notes == []


@pytest.mark.parametrize(
    ("glued", "expected", "count"),
    [
        (" dansDans", " dans Dans", 1),
        ("Il entre dans la forêtEt puis s'arrête.", "Il entre dans la forêt Et puis s'arrête.", 1),
        (" l'aventureEt", " l'aventure Et", 1),
        ("OuiOui", "Oui Oui", 1),  # le même mot deux fois, même avec sa majuscule
        ("étéÉté", "été Été", 1),
    ],
)
def test_glued_words_get_their_space_back(glued: str, expected: str, count: int) -> None:
    assert split_glued(glued) == (expected, count)


@pytest.mark.parametrize(
    "name", [" McRastas", " LeBron", " MacGregor", " iPhone", " macOS", " PNJ", " Faerûn"]
)
def test_names_with_inner_capitals_are_left_alone(name: str) -> None:
    assert split_glued(name) == (name, 0)
