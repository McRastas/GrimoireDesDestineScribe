"""Le contrôle qualité voit ce qui est perdu, en double, mal attribué ou mal daté."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from fakes import FakeActivityDetector, FakeTranscriber, fake_loader
from scribe_transcriber.chronicle import (
    Overlap,
    QualityReport,
    build_utterances,
    check_quality,
    find_overlaps,
    segment_interventions,
)
from scribe_transcriber.config import Settings
from scribe_transcriber.models import Utterance
from scribe_transcriber.pipeline import build_transcript, render_chronicle
from scribe_transcriber.storage import list_segments, load_session
from scribe_transcriber.transcription import transcribe_segments


@pytest.fixture
def scene(settings: Settings, make_session: Callable[..., Path]) -> dict:
    """Une session transcrite de bout en bout, avec la détection de voix."""
    session = load_session(make_session(segments={"111": [0, 10], "222": [5]}))
    segments = list_segments(session)
    transcription = transcribe_segments(
        segments,
        FakeTranscriber(),
        audio_loader=fake_loader,
        activity_detector=FakeActivityDetector(),
    )
    utterances = build_utterances(session, transcription.pieces)
    interventions = segment_interventions(utterances, max_pause=settings.merge_gap)
    return {
        "session": session,
        "segments": segments,
        "transcription": transcription,
        "utterances": utterances,
        "interventions": interventions,
    }


def check(scene: dict, settings: Settings, **changes: object) -> list[str]:
    return report_for(scene, settings, **changes).alerts


def report_for(scene: dict, settings: Settings, **changes: object) -> QualityReport:
    values = {**scene, **changes}
    transcription = values["transcription"]
    interventions = values["interventions"]
    report = check_quality(
        values["session"],
        values["segments"],
        transcription.pieces,
        transcription.speech,
        values.get("unreadable", transcription.unreadable),
        values["utterances"],
        interventions,
        values.get("overlaps", find_overlaps(interventions)),
        settings.timezone,
        glued_words=values.get("glued_words", 0),
    )
    return report


def test_a_clean_transcription_has_no_alert(scene: dict, settings: Settings) -> None:
    assert check(scene, settings) == []


def test_a_lost_word_is_reported(scene: dict, settings: Settings) -> None:
    first, *rest = scene["interventions"]
    shortened = replace(first, words=first.words[1:])

    alerts = check(scene, settings, interventions=[shortened, *rest])

    assert any(alert.startswith("Mots perdus au découpage : « Vous »") for alert in alerts)


def test_a_word_given_to_the_wrong_player_is_reported(scene: dict, settings: Settings) -> None:
    first, *rest = scene["interventions"]
    stolen = replace(first, speaker_id="222")

    alerts = check(scene, settings, interventions=[stolen, *rest])

    assert any("attribués au mauvais joueur" in alert for alert in alerts)


def test_an_unknown_speaker_is_reported(scene: dict, settings: Settings) -> None:
    first, *rest = scene["interventions"]
    alerts = check(scene, settings, interventions=[replace(first, speaker_id="999"), *rest])
    assert any("absentes de la liste des participants : 999" in alert for alert in alerts)


def test_an_unreadable_recording_is_reported(scene: dict, settings: Settings) -> None:
    lost = scene["segments"][0]
    alerts = check(scene, settings, unreadable=[lost])
    assert any("illisibles, leur contenu manque : 111 à 20:00:00" in a for a in alerts)


def test_times_outside_the_session_are_reported(scene: dict, settings: Settings) -> None:
    first, *rest = scene["interventions"]
    early = replace(first, start=first.start - timedelta(hours=1))

    alerts = check(scene, settings, interventions=[early, *rest])

    assert any("hors des horaires de la session" in alert for alert in alerts)


def test_a_duplicated_reply_is_reported(scene: dict, settings: Settings) -> None:
    first, *rest = scene["interventions"]
    double = replace(first, start=first.start + timedelta(milliseconds=500), words=())

    alerts = check(scene, settings, interventions=[first, double, *rest])

    assert any(alert.startswith("Répliques en double") for alert in alerts)


def test_doubtful_times_are_counted_without_alert(scene: dict, settings: Settings) -> None:
    first, *rest = scene["interventions"]
    instant = replace(first, end=first.start, words=(replace(first.words[0], end=first.start),))

    report = report_for(scene, settings, interventions=[instant, *rest])

    assert "Horodatages incertains : 1 (signalés à leur place)" in report.facts
    # Pas une alerte : l'heure est douteuse, mais rien n'est perdu ni incohérent
    assert not any("incertain" in alert for alert in report.alerts)


def test_glued_words_are_counted(scene: dict, settings: Settings) -> None:
    report = report_for(scene, settings, glued_words=2)
    assert "Espaces rétablis entre deux mots collés par Whisper (« dansDans ») : 2" in report.facts


def test_an_inconsistent_overlap_is_reported(scene: dict, settings: Settings) -> None:
    interventions: list[Utterance] = scene["interventions"]
    overlaps: list[Overlap | None] = [None] * len(interventions)
    overlaps[0] = Overlap(("Lyra",), timedelta(milliseconds=100))

    alerts = check(scene, settings, overlaps=overlaps)

    assert any("trop court pour être signalé" in alert for alert in alerts)


def test_the_chronicle_reports_its_checks(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    session = load_session(make_session())

    chronicle = render_chronicle(
        session, settings, FakeTranscriber(), fake_loader, FakeActivityDetector()
    )

    assert "- Chevauchements : voix détectée sur chaque piste, 0,3 s au moins" in chronicle.markdown
    assert "- Contrôle qualité : aucun problème détecté" in chronicle.markdown
    assert "- Prises de parole : 3 enregistrées, 3 avec du texte" in chronicle.markdown
    assert "- Horodatages incertains : 0 (signalés à leur place)" in chronicle.markdown


def test_raw_transcript_is_written_beside_the_chronicle(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    session = load_session(make_session())

    build_transcript(session, settings, FakeTranscriber(), fake_loader, FakeActivityDetector())

    raw = json.loads((session.directory / "transcription-brute.json").read_text(encoding="utf-8"))
    assert raw["format"] == "scribe-transcription-brute"
    assert raw["model"] == "tiny"
    first = raw["segments"][0]
    assert first["speaker"] == "Gaetan"
    assert first["start"] == "2026-12-18T20:00:00.000+01:00"
    assert first["speech"] == [["2026-12-18T20:00:00.000+01:00", "2026-12-18T20:00:02.000+01:00"]]
    assert first["pieces"][0]["text"] == "Vous entrez dans la taverne."
    assert first["pieces"][0]["words"][0]["text"] == " Vous"
    transcript = (session.directory / "transcript.md").read_text(encoding="utf-8")
    assert "- Transcription brute : transcription-brute.json" in transcript
