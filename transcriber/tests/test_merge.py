from datetime import UTC, datetime, timedelta
from pathlib import Path

from scribe_transcriber.chronicle import build_utterances, merge_consecutive
from scribe_transcriber.models import AudioSegment, SessionInfo, TimedText, Utterance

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


def utterance(speaker: str, start_s: float, end_s: float, text: str) -> Utterance:
    return Utterance(
        speaker_id=speaker,
        speaker_name=speaker,
        start=T0 + timedelta(seconds=start_s),
        end=T0 + timedelta(seconds=end_s),
        text=text,
    )


def test_build_utterances_uses_absolute_time_and_sorts() -> None:
    gaetan = AudioSegment("111", Path("a.ogg"), T0)
    lyra = AudioSegment("222", Path("b.ogg"), T0 + timedelta(seconds=2))
    transcribed = [
        (gaetan, [TimedText(0.0, 1.0, "Bonjour."), TimedText(5.0, 6.0, "Vous entrez.")]),
        (lyra, [TimedText(0.5, 1.5, "Salut !")]),
    ]

    result = build_utterances(make_session(), transcribed)

    assert [u.text for u in result] == ["Bonjour.", "Salut !", "Vous entrez."]
    assert result[1].speaker_name == "Lyra"
    assert result[1].start == T0 + timedelta(seconds=2.5)


def test_unknown_speaker_falls_back_to_id() -> None:
    stranger = AudioSegment("999", Path("c.ogg"), T0)
    result = build_utterances(make_session(), [(stranger, [TimedText(0, 1, "Hé !")])])
    assert result[0].speaker_name == "999"


def test_merge_same_speaker_within_gap() -> None:
    merged = merge_consecutive(
        [utterance("A", 0, 2, "Je pousse"), utterance("A", 3, 5, "la porte.")],
        max_gap=timedelta(seconds=4),
    )
    assert len(merged) == 1
    assert merged[0].text == "Je pousse la porte."
    assert merged[0].end == T0 + timedelta(seconds=5)


def test_no_merge_across_speakers_or_long_pause() -> None:
    merged = merge_consecutive(
        [
            utterance("A", 0, 2, "Un."),
            utterance("B", 2, 3, "Deux."),
            utterance("B", 10, 11, "Trois."),
        ],
        max_gap=timedelta(seconds=4),
    )
    assert [u.text for u in merged] == ["Un.", "Deux.", "Trois."]
