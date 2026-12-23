from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scribe_transcriber.models import SessionInfo, Utterance
from scribe_transcriber.render import (
    escape_markdown,
    format_duration,
    render_markdown,
    render_summary,
    transcript_filename,
    window_start,
)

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
