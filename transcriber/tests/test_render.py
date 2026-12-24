from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scribe_transcriber.chronicle import Overlap, QualityReport
from scribe_transcriber.chronicle.render import (
    escape_markdown,
    format_clock,
    format_duration,
    format_overlap,
    format_seconds,
    render_markdown,
    render_summary,
    transcript_filename,
    window_start,
)
from scribe_transcriber.models import SessionInfo, SpokenWord, Utterance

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


def test_clock_shows_milliseconds_in_local_time() -> None:
    assert format_clock(T0 + timedelta(seconds=52.3406), PARIS) == "20:00:52.340"


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def said(speaker_id: str, name: str, start: datetime, end: datetime, text: str) -> Utterance:
    """Une intervention dont chaque mot est daté (ici, un seul mot qui la couvre)."""
    return Utterance(
        speaker_id, name, start, end, text, words=(SpokenWord(start, end, f" {text}"),)
    )


def test_render_markdown(session: SessionInfo) -> None:
    interventions = [
        said("222", "*Lyra*", at(1), at(2), "Salut."),
        said("111", "Gaetan", at(3), at(4), "Bienvenue."),
        said("111", "Gaetan", at(13), at(14), "Plus tard."),
    ]

    markdown = render_markdown(
        session,
        interventions,
        PARIS,
        model="large-v3-turbo",
        language="fr",
        raw_file="transcription-brute.json",
    )

    assert markdown.startswith(
        "# Chronique du 18/12/2026 — Taverne\n"
        "\n"
        "- Début : 20:00:00\n"  # heure de Paris
        "- Fin : 23:12:00\n"
        "- Durée : 3 h 12 min\n"
        # Ordre de première prise de parole, puis les participants restés muets
        "- Participants : \\*Lyra\\*, Gaetan, Muet\n"
        "- Interventions : 3\n"
        "- Langue : Français\n"
        "- Modèle de transcription : large-v3-turbo\n"
        "- Horodatage : horloge commune à toutes les pistes, affiché à la milliseconde ; "
        "précision réelle de quelques dixièmes de seconde ; les heures douteuses sont "
        "signalées (« Horodatage incertain »)\n"
        "- Chevauchements : d'après les mots reconnus, 0,3 s au moins ; "
        "« potentiel » quand seules les bornes des interventions sont connues\n"
        "- Transcription brute : transcription-brute.json "
        "(tout ce que Whisper a produit, sans traitement)\n"
        "\n"
        "---\n"
    )
    # Tranches de 5 minutes en titres ; chaque intervention avec son début et sa fin.
    # Deux espaces en fin de ligne : retour à la ligne en Markdown
    assert markdown.endswith(
        "## 20:00 – 20:05\n"
        "\n"
        "**[20:01:00.000 → 20:02:00.000] \\*Lyra\\***  \n"
        "Salut.\n"
        "\n"
        "**[20:03:00.000 → 20:04:00.000] Gaetan**  \n"
        "Bienvenue.\n"
        "\n"
        "---\n"
        "\n"
        "## 20:10 – 20:15\n"
        "\n"
        "**[20:13:00.000 → 20:14:00.000] Gaetan**  \n"
        "Plus tard.\n"
    )
    assert "20:05 – 20:10" not in markdown  # tranche sans intervention sautée


def test_header_options(session: SessionInfo) -> None:
    markdown = render_markdown(session, [], PARIS)
    assert "Modèle de transcription" not in markdown
    assert "Langue" not in markdown
    assert "Transcription brute" not in markdown
    assert "- Langue : pt" in render_markdown(session, [], PARIS, language="pt")
    detected = render_markdown(session, [], PARIS, speech_detected=True)
    assert "- Chevauchements : voix détectée sur chaque piste, 0,3 s au moins" in detected


def test_render_markdown_across_midnight(session: SessionInfo) -> None:
    late = datetime(2026, 12, 18, 22, 58, tzinfo=UTC)  # 23:58 à Paris
    interventions = [
        said("111", "Gaetan", late, late + timedelta(seconds=20), "Dernière scène."),
        said(
            "222", "*Lyra*", late + timedelta(minutes=3), late + timedelta(minutes=4), "Bonne nuit."
        ),
    ]
    session = replace(session, ended_at=late + timedelta(minutes=5))

    markdown = render_markdown(session, interventions, PARIS)

    assert "## 23:55 – 00:00\n\n**[23:58:00.000 → 23:58:20.000] Gaetan**" in markdown
    assert "## 00:00 – 00:05\n\n**[00:01:00.000 → 00:02:00.000]" in markdown
    # La partie finit le lendemain : la date de fin est précisée
    assert "- Fin : 19/12/2026 00:03:00" in markdown


def test_render_markdown_without_blocks(session: SessionInfo) -> None:
    interventions = [
        said("222", "*Lyra*", at(1), at(2), "Salut."),
        said("111", "Gaetan", at(3), at(4), "Bienvenue."),
    ]

    markdown = render_markdown(session, interventions, PARIS, block_minutes=0)

    assert "##" not in markdown
    assert markdown.endswith(
        "---\n"
        "\n"
        "**[20:01:00.000 → 20:02:00.000] \\*Lyra\\***  \n"
        "Salut.\n"
        "\n"
        "**[20:03:00.000 → 20:04:00.000] Gaetan**  \n"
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


@pytest.mark.parametrize(
    ("overlap", "expected"),
    [
        (Overlap(("Ohko",), timedelta(seconds=1)), "[Chevauchement avec Ohko : 1,0 s]"),
        (Overlap(("Ohko",), timedelta(seconds=0.34)), "[Chevauchement avec Ohko : 0,3 s]"),
        (
            Overlap(("Ohko", "Lift"), timedelta(seconds=2.6), certain=False),
            "[Chevauchement potentiel avec Ohko et Lift : 2,6 s]",
        ),
        (
            Overlap(("A", "*B*", "C"), timedelta(seconds=65)),
            r"[Chevauchement avec A, \*B\* et C : 1 min 05 s]",
        ),
    ],
)
def test_format_overlap(overlap: Overlap, expected: str) -> None:
    assert format_overlap(overlap) == expected


def test_format_seconds() -> None:
    assert format_seconds(timedelta(seconds=0.44)) == "0,4 s"
    assert format_seconds(timedelta(seconds=59.4)) == "59,4 s"
    assert format_seconds(timedelta(seconds=120)) == "2 min 00 s"


def seconds(value: float) -> datetime:
    return T0 + timedelta(minutes=1, seconds=value)  # à partir de 20:01:00, heure de Paris


def test_overlap_and_notes_are_shown_under_the_speaker(session: SessionInfo) -> None:
    gaetan = said("111", "Gaetan", seconds(0), seconds(10), "Le garde pose la main sur son épée.")
    lyra = replace(
        said("222", "Lyra", seconds(4), seconds(6), "Je sors ma hache !"),
        notes=("Boucle de Whisper réduite : « hache » répété 5 fois",),
    )
    overlaps = [None, Overlap(("Gaetan",), timedelta(seconds=2))]

    markdown = render_markdown(session, [gaetan, lyra], PARIS, overlaps=overlaps)

    assert (
        "**[20:01:04.000 → 20:01:06.000] Lyra**  \n"
        "[Chevauchement avec Gaetan : 2,0 s]  \n"
        "[Boucle de Whisper réduite : « hache » répété 5 fois]  \n"
        "Je sors ma hache !\n"
    ) in markdown


def test_invented_and_unrecognized_are_flagged_in_place(session: SessionInfo) -> None:
    invented = Utterance(
        "111", "Gaetan", seconds(0), seconds(3), "Sous-titres par Amara.org", invented=True
    )
    voice = Utterance("222", "Lyra", seconds(5), seconds(7), "", unrecognized=True)

    markdown = render_markdown(session, [invented, voice], PARIS)

    assert (
        "**[20:01:00.000 → 20:01:03.000] Gaetan**  \n"
        "[Phrase probablement inventée par Whisper sur du silence, écartée : "
        "« Sous-titres par Amara.org »]\n"
    ) in markdown
    assert "**[20:01:05.000 → 20:01:07.000] Lyra**  \n[Voix détectée, mais non transcrite]\n" in (
        markdown
    )
    assert "- Interventions : 1" in markdown  # la phrase inventée ne compte pas


def test_doubtful_times_are_flagged_in_place(session: SessionInfo) -> None:
    # Un mot que Whisper plaçait hors de son enregistrement, ramené à son bord : durée nulle
    instant = Utterance(
        "111",
        "Gaetan",
        seconds(0),
        seconds(0),
        "Alors",
        words=(SpokenWord(seconds(0), seconds(0), " Alors", outside=True),),
    )
    # Une phrase rendue sans le détail des mots : seules ses bornes sont connues
    whole = Utterance(
        "222",
        "Lyra",
        seconds(5),
        seconds(8),
        "On y va.",
        words=(SpokenWord(seconds(5), seconds(8), " On y va.", exact=False),),
    )
    brief = said("111", "Gaetan", seconds(10), seconds(10.04), "Hm.")
    fine = said("222", "Lyra", seconds(12), seconds(13), "D'accord.")

    markdown = render_markdown(session, [instant, whole, brief, fine], PARIS)

    assert (
        "**[20:01:00.000 → 20:01:00.000] Gaetan**  \n"
        "[Horodatage incertain : durée nulle ; "
        "Whisper plaçait un mot hors de son enregistrement]  \n"
        "Alors\n"
    ) in markdown
    assert (
        "**[20:01:05.000 → 20:01:08.000] Lyra**  \n"
        "[Horodatage incertain : datée d'après la phrase entière, sans le détail des mots]  \n"
        "On y va.\n"
    ) in markdown
    assert "[Horodatage incertain : durée de 40 ms]  \nHm.\n" in markdown
    assert "**[20:01:12.000 → 20:01:13.000] Lyra**  \nD'accord.\n" in markdown


def test_quality_report_is_summarized_and_detailed(session: SessionInfo) -> None:
    clean = QualityReport(facts=["Mots reconnus : 12"])
    markdown = render_markdown(session, [], PARIS, quality=clean)
    assert "- Contrôle qualité : aucun problème détecté" in markdown
    assert markdown.endswith(
        "## Contrôle qualité\n\n- Mots reconnus : 12\n\n"
        "Aucune alerte : rien de perdu, rien en double, horodatages cohérents.\n"
    )

    alerted = QualityReport(facts=[], alerts=["Mots perdus au découpage : « porte »"])
    markdown = render_markdown(session, [], PARIS, quality=alerted)
    assert "- Contrôle qualité : 1 alerte, détaillée en fin de chronique" in markdown
    assert "Alertes :\n\n- Mots perdus au découpage : « porte »\n" in markdown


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
    markdown = render_markdown(replace(session, not_recorded=count), [], PARIS)
    if expected is None:
        assert "Non enregistrés" not in markdown
    else:
        assert expected in markdown
