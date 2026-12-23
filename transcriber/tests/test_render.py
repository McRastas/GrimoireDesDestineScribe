from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scribe_transcriber.chronicle.render import (
    Overlap,
    escape_markdown,
    find_overlaps,
    format_duration,
    format_overlap,
    format_seconds,
    render_markdown,
    render_summary,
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

    markdown = render_markdown(session, utterances, PARIS, model="large-v3-turbo", language="fr")

    assert markdown.startswith(
        "# Chronique du 18/12/2026 — Taverne\n"
        "\n"
        "- Début : 20:00:00\n"  # heure de Paris
        "- Fin : 23:12:00\n"
        "- Durée : 3 h 12 min\n"
        # Ordre de première prise de parole, puis les participants restés muets
        "- Participants : \\*Lyra\\*, Gaetan, Muet\n"
        "- Répliques : 3\n"
        "- Langue : Français\n"
        "- Modèle de transcription : large-v3-turbo\n"
        "\n"
        "---\n"
    )
    # Tranches de 5 minutes en titres ; chaque réplique avec son début et sa fin.
    # Deux espaces en fin de ligne : retour à la ligne en Markdown
    assert markdown.endswith(
        "## 20:00 – 20:05\n"
        "\n"
        "**[20:01:00 → 20:02:00] \\*Lyra\\***  \n"
        "Salut.\n"
        "\n"
        "**[20:03:00 → 20:04:00] Gaetan**  \n"
        "Bienvenue.\n"
        "\n"
        "---\n"
        "\n"
        "## 20:10 – 20:15\n"
        "\n"
        "**[20:13:00 → 20:14:00] Gaetan**  \n"
        "Plus tard.\n"
    )
    assert "20:05 – 20:10" not in markdown  # tranche sans réplique sautée


def test_model_and_language_are_optional(session: SessionInfo) -> None:
    markdown = render_markdown(session, [], PARIS)
    assert "Modèle de transcription" not in markdown
    assert "Langue" not in markdown
    assert "- Langue : pt" in render_markdown(session, [], PARIS, language="pt")


def test_render_markdown_across_midnight(session: SessionInfo) -> None:
    late = datetime(2026, 12, 18, 22, 58, tzinfo=UTC)  # 23:58 à Paris
    utterances = [
        Utterance("111", "Gaetan", late, late + timedelta(seconds=20), "Dernière scène."),
        Utterance(
            "222", "*Lyra*", late + timedelta(minutes=3), late + timedelta(minutes=4), "Bonne nuit."
        ),
    ]
    session = replace(session, ended_at=late + timedelta(minutes=5))

    markdown = render_markdown(session, utterances, PARIS)

    assert "## 23:55 – 00:00\n\n**[23:58:00 → 23:58:20] Gaetan**" in markdown
    assert "## 00:00 – 00:05\n\n**[00:01:00 → 00:02:00]" in markdown
    # La partie finit le lendemain : la date de fin est précisée
    assert "- Fin : 19/12/2026 00:03:00" in markdown


def test_render_markdown_without_blocks(session: SessionInfo) -> None:
    utterances = [
        Utterance("222", "*Lyra*", at(1), at(2), "Salut."),
        Utterance("111", "Gaetan", at(3), at(4), "Bienvenue."),
    ]

    markdown = render_markdown(session, utterances, PARIS, block_minutes=0)

    assert "##" not in markdown
    assert markdown.endswith(
        "---\n"
        "\n"
        "**[20:01:00 → 20:02:00] \\*Lyra\\***  \n"
        "Salut.\n"
        "\n"
        "**[20:03:00 → 20:04:00] Gaetan**  \n"
        "Bienvenue.\n"
    )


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


def test_find_overlaps() -> None:
    assert find_overlaps(SCENE) == [
        None,
        Overlap(("Gaetan",), timedelta(seconds=2)),  # Lyra parle de 4 à 6 s, Gaetan jusqu'à 10 s
        None,  # Gaetan reprend juste quand Lyra a fini
        None,  # une demi-seconde : imprécision, pas une interruption
    ]


def test_overlap_names_everybody_still_talking() -> None:
    scene = [
        Utterance("111", "Gaetan", seconds(0), seconds(10), "Le dragon se réveille."),
        Utterance("222", "Lyra", seconds(2), seconds(9), "On court !"),
        Utterance("333", "Bill", seconds(5), seconds(8), "Attendez-moi !"),
    ]
    assert find_overlaps(scene)[2] == Overlap(("Gaetan", "Lyra"), timedelta(seconds=3))


@pytest.mark.parametrize(
    ("overlap", "expected"),
    [
        (Overlap(("Ohko",), timedelta(seconds=1)), "[Chevauchement avec Ohko : 1 seconde]"),
        (Overlap(("Ohko",), timedelta(seconds=0.4)), "[Chevauchement avec Ohko : 1 seconde]"),
        (
            Overlap(("Ohko", "Lift"), timedelta(seconds=2.6)),
            "[Chevauchement avec Ohko et Lift : 3 secondes]",
        ),
        (
            Overlap(("A", "*B*", "C"), timedelta(seconds=65)),
            r"[Chevauchement avec A, \*B\* et C : 1 min 05 s]",
        ),
    ],
)
def test_format_overlap(overlap: Overlap, expected: str) -> None:
    assert format_overlap(overlap) == expected


def test_format_seconds_never_shows_zero() -> None:
    assert format_seconds(timedelta(0)) == "1 seconde"
    assert format_seconds(timedelta(seconds=59.4)) == "59 secondes"
    assert format_seconds(timedelta(seconds=120)) == "2 min 00 s"


def test_overlap_is_shown_under_the_speaker(session: SessionInfo) -> None:
    markdown = render_markdown(session, SCENE, PARIS)
    assert (
        "**[20:01:04 → 20:01:06] Lyra**  \n"
        "[Chevauchement avec Gaetan : 2 secondes]  \n"
        "Je sors ma hache !\n"
    ) in markdown
    # La réplique coupée n'est pas marquée, ni celle qui commence à peine avant la fin
    assert markdown.count("Chevauchement") == 1


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (0, None),
        (1, "- Non enregistrés : 1 participant, dont les paroles n'apparaissent pas"),
        (2, "- Non enregistrés : 2 participants, dont les paroles n'apparaissent pas"),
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
