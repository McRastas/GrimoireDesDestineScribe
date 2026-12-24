"""Les mots de Whisper se recollent sans mot coupé ni mot collé."""

import pytest

from scribe_transcriber.text import attaches_to_previous, join_words, opens


def test_words_with_their_leading_space_give_back_the_sentence() -> None:
    assert join_words([" Je", " pousse", " la", " porte."]) == "Je pousse la porte."


def test_fragments_stay_glued_to_their_word() -> None:
    # Ce que faster-whisper rend pour « l'aventure », « peut-être » et « Tu viens ? »
    assert join_words([" l", "'aventure"]) == "l'aventure"
    assert join_words([" peut", "-être"]) == "peut-être"
    assert join_words([" Tu", " viens", " ?"]) == "Tu viens ?"


def test_a_missing_leading_space_is_restored() -> None:
    # Une phrase de Whisper qui commence sans espace de tête, recollée à la précédente
    assert join_words([" Je", " vais", " dans", "Dans", " la", " forêt."]) == (
        "Je vais dans Dans la forêt."
    )
    assert join_words([" Fin.", "Suite"]) == "Fin. Suite"
    # Après une apostrophe ou un trait d'union, le mot suivant reste collé
    assert join_words([" aujourd'", "hui"]) == "aujourd'hui"
    assert join_words([" peut-", "être"]) == "peut-être"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (" Bonjour", False),
        ("Dans", False),  # mot privé de son espace de tête : un nouveau mot
        ("'aventure", True),
        ("-être", True),
        (",", True),
        (" ?", True),  # point d'interrogation précédé d'une espace, à la française
        (" »", True),
        (" «", False),  # ouvrant : va avec le mot suivant
        ("", False),
    ],
)
def test_attaches_to_previous(text: str, expected: bool) -> None:
    assert attaches_to_previous(text) is expected


def test_opens() -> None:
    assert opens(" «")
    assert opens("(")
    assert not opens(" »")
    assert not opens(" Bonjour")
