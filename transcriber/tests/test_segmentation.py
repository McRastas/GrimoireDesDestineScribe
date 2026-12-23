"""Interventions de 5 à 15 s, coupées aux bons endroits, dans l'ordre réel des échanges."""

from datetime import UTC, datetime, timedelta

from scribe_transcriber.chronicle import segment_interventions
from scribe_transcriber.models import SpokenWord, Utterance

T0 = datetime(2026, 12, 18, 19, 0, tzinfo=UTC)
MAX_PAUSE = timedelta(seconds=4)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def phrase(speaker: str, start: float, text: str, word_seconds: float = 0.4) -> Utterance:
    """Une phrase de Whisper : ses mots s'enchaînent sans pause, à partir de ``start``."""
    words = tuple(
        SpokenWord(at(start + i * word_seconds), at(start + (i + 1) * word_seconds), f" {token}")
        for i, token in enumerate(text.split())
    )
    return Utterance(
        speaker_id=speaker,
        speaker_name=speaker,
        start=words[0].start,
        end=words[-1].end,
        text=text,
        words=words,
    )


def texts(interventions: list[Utterance]) -> list[tuple[str, str]]:
    return [(u.speaker_name, u.text) for u in interventions]


def seconds(u: Utterance) -> float:
    return (u.end - u.start).total_seconds()


def test_a_long_monologue_is_cut_at_sentence_ends() -> None:
    # Le meneur décrit pendant une minute : 15 phrases de 4 s (10 mots), sans pause
    sentence = "Le vent souffle sur les quais de Luskan cette nuit-là."
    monologue = [phrase("Ohko", i * 4.0, sentence) for i in range(15)]

    result = segment_interventions(monologue, max_pause=MAX_PAUSE)

    assert len(result) > 1
    assert all(5 <= seconds(u) <= 15 for u in result[:-1])
    assert all(u.text.endswith("nuit-là.") for u in result)  # jamais au milieu d'une phrase
    assert sum(len(u.words) for u in result) == 150  # aucun mot perdu


def test_a_reply_during_a_pause_starts_a_new_intervention() -> None:
    question = phrase("Ohko", 0.0, "Tu as entendu parler de ces histoires")
    reply = phrase("McRastas", 3.2, "Oui.")
    resumed = phrase("Ohko", 4.0, "d'enfants qui font des blagues ?")

    result = segment_interventions([question, reply, resumed], max_pause=MAX_PAUSE)

    # Sans la réponse, ces deux morceaux d'Ohko formeraient une seule phrase de 5 s
    assert texts(result) == [
        ("Ohko", "Tu as entendu parler de ces histoires"),
        ("McRastas", "Oui."),
        ("Ohko", "d'enfants qui font des blagues ?"),
    ]


def test_talking_over_someone_does_not_cut_their_sentence() -> None:
    narration = phrase("Ohko", 0.0, "Le garde lève son épée et vous barre le passage.")
    interjection = phrase("McRastas", 1.1, "Quoi ?")  # pendant un mot d'Ohko, sans pause

    result = segment_interventions([narration, interjection], max_pause=MAX_PAUSE)

    assert texts(result) == [
        ("Ohko", "Le garde lève son épée et vous barre le passage."),
        ("McRastas", "Quoi ?"),
    ]


def test_short_sentences_of_one_player_are_grouped() -> None:
    first = phrase("Ohko", 0.0, "Vous entrez.")
    second = phrase("Ohko", 1.5, "Il fait sombre.")

    result = segment_interventions([first, second], max_pause=MAX_PAUSE)

    assert texts(result) == [("Ohko", "Vous entrez. Il fait sombre.")]


def test_a_long_pause_always_separates() -> None:
    first = phrase("Ohko", 0.0, "Vous entrez")
    second = phrase("Ohko", 5.0, "dans la taverne.")

    result = segment_interventions([first, second], max_pause=MAX_PAUSE)

    assert len(result) == 2


def test_a_run_on_sentence_is_cut_at_a_comma_after_15_seconds() -> None:
    # 20 s sans point : une virgule vers 16 s
    words = "et puis il " * 13 + "repart, et la porte claque derrière lui encore"
    run_on = phrase("Ohko", 0.0, words, word_seconds=0.4)

    result = segment_interventions([run_on], max_pause=MAX_PAUSE)

    assert len(result) == 2
    assert result[0].text.endswith("repart,")
    assert 15 <= seconds(result[0]) <= 17


def test_invented_and_unrecognized_stay_apart() -> None:
    spoken = phrase("Ohko", 0.0, "Bonjour.")
    invented = Utterance(
        "Ohko", "Ohko", at(1), at(2), "Sous-titres réalisés par Amara.org", invented=True
    )
    voice = Utterance("Lyra", "Lyra", at(0.5), at(1.5), "", unrecognized=True)
    later = phrase("Ohko", 2.5, "Asseyez-vous.")

    result = segment_interventions([spoken, invented, voice, later], max_pause=MAX_PAUSE)

    assert [u.invented for u in result].count(True) == 1
    assert [u.unrecognized for u in result].count(True) == 1
    # Lyra a parlé (sans texte reconnu) pendant la pause d'Ohko : deux interventions d'Ohko
    assert [u.text for u in result if u.speaker_id == "Ohko" and not u.invented] == [
        "Bonjour.",
        "Asseyez-vous.",
    ]


def test_notes_follow_their_words() -> None:
    looped = phrase("Ohko", 0.0, "Je ne sais pas.")
    looped = Utterance(
        **{
            **{f: getattr(looped, f) for f in ("speaker_id", "speaker_name", "start", "end")},
            "text": looped.text,
            "words": looped.words,
            "notes": ("Boucle de Whisper réduite : « Je ne sais pas. » répété 6 fois",),
        }
    )

    [result] = segment_interventions([looped], max_pause=MAX_PAUSE)

    assert result.notes == looped.notes


def test_interventions_are_sorted_by_start() -> None:
    result = segment_interventions(
        [phrase("B", 3.0, "Trois."), phrase("A", 0.0, "Un."), phrase("C", 1.0, "Deux.")],
        max_pause=MAX_PAUSE,
    )
    assert [u.text for u in result] == ["Un.", "Deux.", "Trois."]


def test_a_phrase_without_words_is_never_lost() -> None:
    bare = Utterance("Ohko", "Ohko", at(0), at(2), "Bonjour à tous.")
    [result] = segment_interventions([bare], max_pause=MAX_PAUSE)
    assert result.text == "Bonjour à tous."
    assert (result.start, result.end) == (at(0), at(2))
