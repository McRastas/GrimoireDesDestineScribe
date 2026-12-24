import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import numpy as np
import pytest

from fakes import (
    FakeActivityDetector,
    FakeLanguageModel,
    FakePublisher,
    FakeTranscriber,
    fake_loader,
)
from scribe_transcriber.chronicle import PublishError
from scribe_transcriber.config import NarrationSettings, Settings
from scribe_transcriber.models import TimedText
from scribe_transcriber.narration import NarrationError
from scribe_transcriber.pipeline import (
    interventions_from_raw,
    process_pending,
    process_session,
    render_chronicle,
)
from scribe_transcriber.storage import list_segments, load_session
from scribe_transcriber.transcription import (
    ModelLoadError,
    TranscriptionFailedError,
    transcribe_segments,
)


def test_each_sentence_goes_back_to_its_own_segment(make_session: Callable[..., Path]) -> None:
    directory = make_session(segments={"111": [0, 10, 25], "222": [5]})
    segments = list_segments(load_session(directory))
    transcriber = FakeTranscriber()

    results = dict(transcribe_segments(segments, transcriber, audio_loader=fake_loader).pieces)

    # Un lot par joueur, et non un appel par prise de parole
    assert transcriber.calls == 2
    # Chaque prise de parole retrouve sa phrase, avec des temps relatifs à elle-même
    assert len(results) == 4
    for segment, pieces in results.items():
        [piece] = pieces
        assert (piece.start, piece.end) == pytest.approx((0.0, 2.0))
        expected = (
            "Euh, je lance un sort."
            if segment.speaker_id == "222"
            else "Vous entrez dans la taverne."
        )
        assert piece.text == expected


def test_full_session(settings: Settings, make_session: Callable[..., Path]) -> None:
    directory = make_session()
    publisher = FakePublisher()

    result = process_session(
        directory,
        settings=settings,
        transcriber=FakeTranscriber(),
        publisher=publisher,
        audio_loader=fake_loader,
    )

    assert result.published
    [message] = publisher.published
    assert message["filename"] == "chronique-2026-12-18-20h00.md"
    assert message["content"].count("] Gaetan**  \nVous entrez dans la taverne.\n") == 2
    assert "] Lyra**  \nEuh, je lance un sort.\n" in message["content"]  # hésitation gardée
    assert "- Modèle de transcription : tiny" in message["content"]
    assert (directory / ".published").exists()
    assert not (directory / "audio").exists()  # audio supprimé après publication


def test_volume_leveling_is_applied_and_logged(
    settings: Settings, make_session: Callable[..., Path], caplog: pytest.LogCaptureFixture
) -> None:
    seen_levels: list[float] = []

    class LevelSpy(FakeTranscriber):
        def transcribe(self, audio: np.ndarray) -> list[TimedText]:
            seen_levels.append(float(np.max(np.abs(audio))))
            return []

    def quiet_loader(path: Path) -> np.ndarray:
        return fake_loader(path) * 0.05  # micro très faible : environ -26 à -32 dB

    with caplog.at_level(logging.INFO, logger="scribe_transcriber"):
        process_session(
            make_session(),
            settings=replace(settings, normalize_volume=True),
            transcriber=LevelSpy(),
            publisher=None,
            audio_loader=quiet_loader,
        )

    assert all(level > 0.05 for level in seen_levels)  # Whisper a reçu un son remonté
    assert any("Volume d'origine par joueur" in r.message for r in caplog.records)


def test_consecutive_lines_of_one_player_are_merged(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    # Deux prises de parole à 3 secondes d'intervalle : une seule réplique
    directory = make_session(segments={"111": [0, 3]})
    publisher = FakePublisher()
    process_session(
        directory,
        settings=replace(settings, merge_gap=timedelta(seconds=4)),
        transcriber=FakeTranscriber(),
        publisher=publisher,
        audio_loader=fake_loader,
    )
    assert (
        "] Gaetan**  \nVous entrez dans la taverne. Vous entrez dans la taverne.\n"
        in publisher.published[0]["content"]
    )


def test_dry_run_keeps_everything_then_publish_reuses_transcript(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    transcriber = FakeTranscriber()

    process_session(
        directory,
        settings=settings,
        transcriber=transcriber,
        publisher=None,
        audio_loader=fake_loader,
    )
    assert (directory / "transcript.md").exists()
    assert not (directory / ".published").exists()
    assert (directory / "audio").exists()
    first_calls = transcriber.calls

    process_session(
        directory,
        settings=settings,
        transcriber=transcriber,
        publisher=FakePublisher(),
        audio_loader=fake_loader,
    )
    assert transcriber.calls == first_calls  # pas de nouvelle transcription
    assert (directory / ".published").exists()


def test_keep_audio(settings: Settings, make_session: Callable[..., Path]) -> None:
    directory = make_session()
    process_session(
        directory,
        settings=replace(settings, keep_audio=True),
        transcriber=FakeTranscriber(),
        publisher=FakePublisher(),
        audio_loader=fake_loader,
    )
    assert (directory / "audio").exists()


def test_failing_batch_does_not_break_session(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    class FlakyTranscriber(FakeTranscriber):
        def transcribe(self, audio: np.ndarray) -> list[TimedText]:
            if np.any(audio == 0.25):  # le lot de Lyra
                raise RuntimeError("lot corrompu")
            return super().transcribe(audio)

    publisher = FakePublisher()
    process_session(
        make_session(),
        settings=settings,
        transcriber=FlakyTranscriber(),
        publisher=publisher,
        audio_loader=fake_loader,
    )
    content = publisher.published[0]["content"]
    assert "] Gaetan**  \nVous entrez dans la taverne." in content
    assert "] Lyra**" not in content  # aucune réplique de Lyra


def test_model_load_error_keeps_session_pending(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    class NoModel(FakeTranscriber):
        def transcribe(self, audio: np.ndarray) -> list[TimedText]:
            raise ModelLoadError("pas de réseau")

    directory = make_session()
    publisher = FakePublisher()
    failures = process_pending(
        settings, transcriber=NoModel(), publisher=publisher, audio_loader=fake_loader
    )

    assert failures == 1
    assert publisher.published == []  # surtout pas de chronique vide
    assert not (directory / "transcript.md").exists()
    assert (directory / "audio").exists()  # l'audio est gardé pour la nuit suivante


def test_session_where_every_batch_fails_is_not_published(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    class Broken(FakeTranscriber):
        def transcribe(self, audio: np.ndarray) -> list[TimedText]:
            raise RuntimeError("lot corrompu")

    directory = make_session()
    publisher = FakePublisher()
    with pytest.raises(TranscriptionFailedError):
        process_session(
            directory,
            settings=settings,
            transcriber=Broken(),
            publisher=publisher,
            audio_loader=fake_loader,
        )
    assert publisher.published == []
    assert (directory / "audio").exists()


def test_session_with_only_unreadable_files_is_not_published(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    def loader(path: Path) -> np.ndarray:
        raise ValueError("fichier corrompu")

    with pytest.raises(TranscriptionFailedError):
        process_session(
            make_session(),
            settings=settings,
            transcriber=FakeTranscriber(),
            publisher=FakePublisher(),
            audio_loader=loader,
        )


def test_unreadable_file_is_skipped(settings: Settings, make_session: Callable[..., Path]) -> None:
    def loader(path: Path) -> np.ndarray:
        if path.parent.name == "222":
            raise ValueError("fichier corrompu")
        return fake_loader(path)

    publisher = FakePublisher()
    process_session(
        make_session(),
        settings=settings,
        transcriber=FakeTranscriber(),
        publisher=publisher,
        audio_loader=loader,
    )
    assert "] Gaetan**  \nVous entrez dans la taverne." in publisher.published[0]["content"]


def test_failed_session_stays_pending(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    class BrokenPublisher:
        def publish(self, **_: object) -> None:
            raise PublishError("Discord indisponible")

    directory = make_session()
    failures = process_pending(
        settings,
        transcriber=FakeTranscriber(),
        publisher=BrokenPublisher(),
        audio_loader=fake_loader,
    )

    assert failures == 1
    assert not (directory / ".published").exists()
    assert (directory / "audio").exists()  # rien n'est perdu


def test_progress_is_logged_every_30_seconds_and_at_the_end(
    make_session: Callable[..., Path], caplog: pytest.LogCaptureFixture
) -> None:
    # Trois joueurs : trois lots
    directory = make_session(segments={"111": [0], "222": [5], "333": [10]})
    segments = list_segments(load_session(directory))
    ticks = iter([0, 10, 35, 40, 50])  # départ, après chaque lot, puis la fin

    with caplog.at_level(logging.INFO, logger="scribe_transcriber"):
        transcribe_segments(
            segments, FakeTranscriber(), audio_loader=fake_loader, clock=lambda: next(ticks)
        )

    progress = [
        r.getMessage() for r in caplog.records if "prises de parole transcrites" in r.message
    ]
    assert progress == [
        "… 2 / 3 prises de parole transcrites (35 s écoulées)",
        "… 3 / 3 prises de parole transcrites (50 s écoulées)",
    ]


def test_final_progress_is_not_logged_twice(
    make_session: Callable[..., Path], caplog: pytest.LogCaptureFixture
) -> None:
    # Le dernier lot dépasse justement les 30 secondes : une seule ligne finale
    directory = make_session(segments={"111": [0], "222": [5]})
    segments = list_segments(load_session(directory))
    ticks = iter([0, 10, 45])

    with caplog.at_level(logging.INFO, logger="scribe_transcriber"):
        transcribe_segments(
            segments, FakeTranscriber(), audio_loader=fake_loader, clock=lambda: next(ticks)
        )

    progress = [
        r.getMessage() for r in caplog.records if "prises de parole transcrites" in r.message
    ]
    assert progress == ["… 2 / 2 prises de parole transcrites (45 s écoulées)"]


def with_narration(settings: Settings) -> Settings:
    narration = NarrationSettings(url="http://127.0.0.1:1234/v1", model="faux-modele")
    return replace(settings, narration=narration)


class SilentModel:
    """Modèle éteint : le serveur ne répond pas."""

    name = "eteint"

    def complete(self, system: str, prompt: str, *, max_tokens: int) -> str:
        raise NarrationError("Le serveur du modèle ne répond pas")


def test_replies_rebuilt_from_the_raw_transcript_match_the_chronicle(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    session = load_session(make_session())
    chronicle = render_chronicle(
        session, settings, FakeTranscriber(), fake_loader, FakeActivityDetector()
    )

    rebuilt = interventions_from_raw(session, chronicle.raw, merge_gap=settings.merge_gap)

    def key(u):
        return (u.speaker_id, u.start, u.end, u.text, u.unrecognized, u.invented)

    assert [key(u) for u in rebuilt] == [key(u) for u in chronicle.interventions]
    # Un joueur à laisser de côté (refus) disparaît
    without = interventions_from_raw(
        session, chronicle.raw, merge_gap=settings.merge_gap, exclude=frozenset({"222"})
    )
    assert {u.speaker_id for u in without} == {"111"}


def test_story_is_published_instead_of_the_transcript(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    publisher = FakePublisher()

    result = process_session(
        directory,
        settings=with_narration(settings),
        transcriber=FakeTranscriber(),
        publisher=publisher,
        audio_loader=fake_loader,
        language_model=FakeLanguageModel(),
    )

    assert result.published
    assert result.story == directory / "recit.md"
    [message] = publisher.published
    story = (directory / "recit.md").read_text(encoding="utf-8")
    assert message["content"] == story  # le récit en pièce jointe, seul
    assert message["filename"] == "chronique-2026-12-18-20h00.md"
    assert message["title"] == "Chronique du 18/12/2026 — Taverne"
    assert "## En bref" in str(message["summary"])
    assert message["followups"]  # le récit découpé pour le fil
    assert "Vous entrez dans la taverne" in story
    assert (directory / "transcript.md").exists()  # gardée, jamais publiée


def test_session_waits_when_the_model_does_not_answer(
    settings: Settings, make_session: Callable[..., Path], caplog: pytest.LogCaptureFixture
) -> None:
    directory = make_session()
    publisher = FakePublisher()
    narrated = with_narration(settings)

    result = process_session(
        directory,
        settings=narrated,
        transcriber=FakeTranscriber(),
        publisher=publisher,
        audio_loader=fake_loader,
        language_model=SilentModel(),
    )

    assert not result.published
    assert publisher.published == []  # surtout pas la transcription à la place du récit
    assert not (directory / ".published").exists()
    assert "nouvel essai au prochain passage" in caplog.text

    # La nuit suivante, le modèle répond : le récit est écrit sans retranscrire
    transcriber = FakeTranscriber()
    process_session(
        directory,
        settings=narrated,
        transcriber=transcriber,
        publisher=publisher,
        audio_loader=fake_loader,
        language_model=FakeLanguageModel(),
    )
    assert transcriber.calls == 0
    assert len(publisher.published) == 1


def test_story_edited_by_hand_is_published_as_is(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    edited = "# Mon récit\n\n## En bref\n\nRetouché.\n"
    (directory / "recit.md").write_text(edited, encoding="utf-8")
    publisher = FakePublisher()

    process_session(
        directory,
        settings=with_narration(settings),
        transcriber=FakeTranscriber(),
        publisher=publisher,
        audio_loader=fake_loader,
        language_model=SilentModel(),  # pas sollicité
    )

    assert publisher.published[0]["content"] == edited
