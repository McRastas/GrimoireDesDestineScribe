from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scribe_transcriber.chronicle.render import (
    escape_markdown,
    format_duration,
    render_markdown,
    render_summary,
    simultaneous_flags,
    transcript_filename,
    window_start,
)
from scribe_transcriber.models import SessionInfo, Utterance

PARIS = ZoneInfo("Europe/Paris")
T0 = datetime(2026, 12, 18, 19, 0, tzinfo=UTC)


@pytest.fixture
def session() -> SessionInfo:
    return SessionInfo(
        session_id="s",
        directory=Path("/nulle/part"),
        guild_id="1",
        channel_id="42",
        channel_name="Taverne",
        started_at=T0,
        ended_at=T0 + timedelta(hours=3, minutes=12),
        end_reason="command",
        participants={"111": "Gaetan", "222": "*Lyra*", "333": "Muet"},
    )


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        (timedelta(seconds=30), "moins d'une minute"),
        (timedelta(minutes=45), "45 min"),
        (timedelta(hours=2), "2 h"),
        (timedelta(hours=3, minutes=5), "3 h 05 min"),
    ],
)
def test_format_duration(duration: timedelta, expected: str) -> None:
    assert format_duration(duration) == expected


def test_escape_markdown() -> None:
    assert escape_markdown("*Lyra*_du_Nord") == r"\*Lyra\*\_du\_Nord"


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def test_render_markdown(session: SessionInfo) -> None:
    utterances = [
        Utterance("222", "*Lyra*", at(1), at(2), "Salut."),
        Utterance("111", "Gaetan", at(3), at(4), "Bienvenue."),
        Utterance("111", "Gaetan", at(13), at(14), "Plus tard."),
    ]

    markdown = render_markdown(session, utterances, PARIS)

    assert markdown.startswith("# 📜 Chronique du 18/12/2026 — Taverne\n")
    assert "20:00 → 23:12 (3 h 12 min)" in markdown  # heure de Paris
    # Ordre de première prise de parole, puis les participants restés muets
    assert r"**Participants** : \*Lyra\*, Gaetan, Muet" in markdown
    # Tranches de 5 minutes, deux espaces en fin de ligne pour le retour à la ligne
    assert markdown.endswith(
        "**[20:00 - 20:05]**  \n"
        "Salut. (\\*Lyra\\*)  \n"
        "Bienvenue. (Gaetan)  \n"
        "\n"
        "**[20:10 - 20:15]**  \n"
        "Plus tard. (Gaetan)\n"
    )
    assert "20:05 - 20:10" not in markdown  # tranche sans réplique sautée


def test_render_markdown_across_midnight(session: SessionInfo) -> None:
    late = datetime(2026, 12, 18, 22, 58, tzinfo=UTC)  # 23:58 à Paris
    utterances = [
        Utterance("111", "Gaetan", late, late + timedelta(seconds=20), "Dernière scène."),
        Utterance(
            "222", "*Lyra*", late + timedelta(minutes=3), late + timedelta(minutes=4), "Bonne nuit."
        ),
    ]

    markdown = render_markdown(session, utterances, PARIS)

    assert "**[23:55 - 00:00]**  \nDernière scène. (Gaetan)" in markdown
    assert "**[00:00 - 00:05]**  \nBonne nuit." in markdown


def test_render_markdown_one_line_per_utterance(session: SessionInfo) -> None:
    utterances = [
        Utterance("222", "*Lyra*", at(1), at(2), "Salut."),
        Utterance("111", "Gaetan", at(3), at(4), "Bienvenue."),
    ]

    markdown = render_markdown(session, utterances, PARIS, block_minutes=0)

    assert r"**[20:01] \*Lyra\*** : Salut." in markdown
    assert markdown.endswith("**[20:03] Gaetan** : Bienvenue.\n")


@pytest.mark.parametrize(
    ("hour", "minute", "second", "minutes", "expected"),
    [
        (21, 24, 59, 5, (21, 20)),
        (21, 25, 0, 5, (21, 25)),
        (21, 3, 0, 7, (21, 0)),  # tranches de 7 min comptées depuis minuit
        (22, 10, 0, 60, (22, 0)),
    ],
)
def test_window_start(
    hour: int, minute: int, second: int, minutes: int, expected: tuple[int, int]
) -> None:
    moment = datetime(2026, 12, 18, hour, minute, second, tzinfo=PARIS)
    assert window_start(moment, minutes) == datetime(2026, 12, 18, *expected, tzinfo=PARIS)


def test_render_markdown_without_utterances(session: SessionInfo) -> None:
    assert "Aucune parole n'a pu être retranscrite" in render_markdown(session, [], PARIS)


def test_summary_and_filename(session: SessionInfo) -> None:
    summary = render_summary(session, PARIS)
    assert len(summary) < 2000
    assert "3 participants" in summary
    assert transcript_filename(session, PARIS) == "chronique-2026-12-18-20h00.md"


def seconds(value: float) -> datetime:
    return T0 + timedelta(minutes=1, seconds=value)  # à partir de 20:01:00, heure de Paris


SCENE = [
    Utterance("111", "Gaetan", seconds(0), seconds(10), "Le garde pose la main sur son épée."),
    Utterance("222", "Lyra", seconds(4), seconds(6), "Je sors ma hache !"),
    Utterance("111", "Gaetan", seconds(10), seconds(15), "Il vous demande ce que vous faites là."),
    # Ne commence qu'une demi-seconde avant la fin de Gaetan : imprécision, pas une interruption
    Utterance("222", "Lyra", seconds(14.5), seconds(16), "On vient boire."),
]


def test_simultaneous_flags() -> None:
    assert simultaneous_flags(SCENE) == [False, True, False, False]


def test_simultaneous_speech_is_marked(session: SessionInfo) -> None:
    markdown = render_markdown(session, SCENE, PARIS)
    assert "Je sors ma hache ! (Lyra, en même temps)  \n" in markdown
    assert "On vient boire. (Lyra)\n" in markdown


def test_simultaneous_speech_in_one_line_format(session: SessionInfo) -> None:
    markdown = render_markdown(session, SCENE, PARIS, block_minutes=0)
    assert "**[20:01] Lyra** (en même temps) : Je sors ma hache !" in markdown
    assert "**[20:01] Lyra** : On vient boire." in markdown


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (0, None),
        (1, "- **Non enregistrés** : 1 participant, dont les paroles n'apparaissent pas"),
        (2, "- **Non enregistrés** : 2 participants, dont les paroles n'apparaissent pas"),
    ],
)
def test_unrecorded_participants_are_counted(
    session: SessionInfo, count: int, expected: str | None
) -> None:
    markdown = render_markdown(replace(session, not_recorded=count), SCENE, PARIS)
    if expected is None:
        assert "Non enregistrés" not in markdown
    else:
        assert expected in markdown
