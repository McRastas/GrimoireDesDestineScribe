"""Parole de chaque joueur sur l'horloge commune, et voix que Whisper n'a pas transcrite."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from scribe_transcriber.chronicle import build_utterances, speech_by_speaker, unrecognized_speech
from scribe_transcriber.models import AudioSegment, SessionInfo, TimedText, Word

T0 = datetime(2026, 12, 18, 19, 0, tzinfo=UTC)


def make_session() -> SessionInfo:
    return SessionInfo(
        session_id="s",
        directory=Path("/nulle/part"),
        guild_id="1",
        channel_id="42",
        channel_name="Taverne",
        started_at=T0,
        ended_at=T0 + timedelta(hours=1),
        end_reason="command",
        participants={"111": "Gaetan", "222": "Lyra"},
    )


def seconds(value: float) -> datetime:
    return T0 + timedelta(seconds=value)


GAETAN = AudioSegment("111", Path("a.ogg"), T0)
LYRA = AudioSegment("222", Path("b.ogg"), seconds(2))


def test_build_utterances_uses_absolute_time_and_sorts() -> None:
    transcribed = [
        (GAETAN, [TimedText(0.0, 1.0, "Bonjour."), TimedText(5.0, 6.0, "Vous entrez.")]),
        (LYRA, [TimedText(0.5, 1.5, "Salut !")]),
    ]

    result = build_utterances(make_session(), transcribed)

    assert [u.text for u in result] == ["Bonjour.", "Salut !", "Vous entrez."]
    assert result[1].speaker_name == "Lyra"
    assert result[1].start == seconds(2.5)


def test_words_get_the_common_clock() -> None:
    piece = TimedText(0.5, 1.5, "Salut toi !", (Word(0.5, 0.9, " Salut"), Word(1.0, 1.5, " toi !")))

    [utterance] = build_utterances(make_session(), [(LYRA, [piece])])

    assert [(w.start, w.end, w.text) for w in utterance.words] == [
        (seconds(2.5), seconds(2.9), " Salut"),
        (seconds(3.0), seconds(3.5), " toi !"),
    ]
    assert all(word.exact for word in utterance.words)


def test_a_phrase_without_words_becomes_one_inexact_word() -> None:
    [utterance] = build_utterances(make_session(), [(GAETAN, [TimedText(0, 2, "Bonjour.")])])
    [word] = utterance.words
    assert (word.start, word.end, word.text, word.exact) == (T0, seconds(2), " Bonjour.", False)


def test_unknown_speaker_falls_back_to_id() -> None:
    stranger = AudioSegment("999", Path("c.ogg"), T0)
    result = build_utterances(make_session(), [(stranger, [TimedText(0, 1, "Hé !")])])
    assert result[0].speaker_name == "999"


def test_voice_without_any_text_is_kept_in_place() -> None:
    silent_lyra = AudioSegment("222", Path("d.ogg"), seconds(30))
    speech = {silent_lyra: [(0.2, 0.6), (1.0, 2.4)], GAETAN: [(0.0, 1.0)]}
    transcribed = [(GAETAN, [TimedText(0.0, 1.0, "Bonjour.", (Word(0.0, 1.0, " Bonjour."),))])]

    [unrecognized] = unrecognized_speech(make_session(), speech, transcribed)

    assert unrecognized.unrecognized
    assert unrecognized.speaker_name == "Lyra"
    assert (unrecognized.start, unrecognized.end) == (seconds(30.2), seconds(32.4))
    assert unrecognized.text == ""


def test_a_short_noise_is_not_reported() -> None:
    cough = AudioSegment("222", Path("e.ogg"), seconds(40))
    assert unrecognized_speech(make_session(), {cough: [(0.0, 0.3)]}, []) == []


def test_long_voice_not_covered_by_words_is_reported() -> None:
    # 10 s de voix, mais Whisper n'a reconnu que les 2 premières secondes
    piece = TimedText(
        0.0, 2.0, "Alors voilà.", (Word(0.0, 1.0, " Alors"), Word(1.0, 2.0, " voilà."))
    )

    [missing] = unrecognized_speech(make_session(), {GAETAN: [(0.0, 10.0)]}, [(GAETAN, [piece])])

    # Au-delà de la marge de 0,3 s autour du dernier mot
    assert (missing.start, missing.end) == (seconds(2.3), seconds(10.0))


def test_an_invented_phrase_does_not_count_as_text() -> None:
    invented = TimedText(0.0, 3.0, "Sous-titres réalisés par Amara.org", invented=True)

    [missing] = unrecognized_speech(make_session(), {GAETAN: [(0.5, 2.5)]}, [(GAETAN, [invented])])

    assert missing.unrecognized


def test_speech_is_gathered_by_speaker_on_the_common_clock() -> None:
    later = AudioSegment("111", Path("f.ogg"), seconds(60))
    result = speech_by_speaker({later: [(1.0, 2.0)], GAETAN: [(0.0, 1.0)], LYRA: [(0.0, 0.5)]})
    assert result["111"] == [(T0, seconds(1)), (seconds(61), seconds(62))]
    assert result["222"] == [(seconds(2), seconds(2.5))]
