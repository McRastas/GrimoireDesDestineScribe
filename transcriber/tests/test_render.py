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


def test_render_markdown(session: SessionInfo) -> None:
    def at(minutes: int):
        return T0 + timedelta(minutes=minutes)

    utterances = [
        Utterance("222", "*Lyra*", at(1), at(2), "Salut."),
        Utterance("111", "Gaetan", at(3), at(4), "Bienvenue."),
    ]

    markdown = render_markdown(session, utterances, PARIS)

    assert markdown.startswith("# 📜 Chronique du 18/12/2026 — Taverne\n")
    assert "20:00 → 23:12 (3 h 12 min)" in markdown  # heure de Paris
    # Ordre de première prise de parole, puis les participants restés muets
    assert r"**Participants** : \*Lyra\*, Gaetan, Muet" in markdown
    assert r"**[20:01] \*Lyra\*** : Salut." in markdown
    assert markdown.endswith("**[20:03] Gaetan** : Bienvenue.\n")


def test_render_markdown_without_utterances(session: SessionInfo) -> None:
    assert "Aucune parole n'a pu être retranscrite" in render_markdown(session, [], PARIS)


def test_summary_and_filename(session: SessionInfo) -> None:
    summary = render_summary(session, PARIS)
    assert len(summary) < 2000
    assert "3 participants" in summary
    assert transcript_filename(session, PARIS) == "chronique-2026-12-18-20h00.md"
