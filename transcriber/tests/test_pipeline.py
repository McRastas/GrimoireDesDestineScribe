import logging
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from scribe_transcriber.config import Settings
from scribe_transcriber.models import TimedText
from scribe_transcriber.pipeline import process_pending, process_session, transcribe_segments
from scribe_transcriber.publish import PublishError, WebhookPublisher
from scribe_transcriber.storage import list_segments, load_session


class FakeTranscriber:
    """Renvoie un texte fixe par fichier, sans modèle ni audio."""

    def __init__(self) -> None:
        self.calls: list[Path] = []

    def transcribe(self, path: Path) -> list[TimedText]:
        self.calls.append(path)
        if "222" in path.parts:
            return [TimedText(0.0, 1.0, "Euh, je lance un sort.")]
        return [TimedText(0.0, 1.0, "Vous entrez dans la taverne.")]


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[dict] = []

    def publish(self, *, summary: str, file_path: Path, filename: str) -> None:
        content = file_path.read_text(encoding="utf-8")
        self.published.append({"summary": summary, "content": content, "filename": filename})


def test_full_session(settings: Settings, make_session: Callable[..., Path]) -> None:
    directory = make_session()
    publisher = FakePublisher()

    result = process_session(
        directory, settings=settings, transcriber=FakeTranscriber(), publisher=publisher
    )

    assert result.published
    [message] = publisher.published
    assert message["filename"] == "chronique-2026-12-18-20h00.md"
    assert "**[20:00] Gaetan** : Vous entrez dans la taverne." in message["content"]
    assert "**[20:00] Lyra** : Je lance un sort." in message["content"]  # hésitation retirée
    assert (directory / ".published").exists()
    assert not (directory / "audio").exists()  # audio supprimé après publication


def test_dry_run_keeps_everything_then_publish_reuses_transcript(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    transcriber = FakeTranscriber()

    process_session(directory, settings=settings, transcriber=transcriber, publisher=None)
    assert (directory / "transcript.md").exists()
    assert not (directory / ".published").exists()
    assert (directory / "audio").exists()
    first_calls = len(transcriber.calls)

    publisher = FakePublisher()
    process_session(directory, settings=settings, transcriber=transcriber, publisher=publisher)
    assert len(transcriber.calls) == first_calls  # pas de nouvelle transcription
    assert (directory / ".published").exists()


def test_keep_audio(settings: Settings, make_session: Callable[..., Path]) -> None:
    directory = make_session()
    process_session(
        directory,
        settings=replace(settings, keep_audio=True),
        transcriber=FakeTranscriber(),
        publisher=FakePublisher(),
    )
    assert (directory / "audio").exists()


def test_unreadable_segment_does_not_break_session(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    class FlakyTranscriber(FakeTranscriber):
        def transcribe(self, path: Path) -> list[TimedText]:
            if "222" in path.parts:
                raise RuntimeError("fichier corrompu")
            return super().transcribe(path)

    publisher = FakePublisher()
    process_session(
        make_session(), settings=settings, transcriber=FlakyTranscriber(), publisher=publisher
    )
    assert "Gaetan" in publisher.published[0]["content"]


def test_failed_session_stays_pending(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    class BrokenPublisher:
        def publish(self, **_: object) -> None:
            raise PublishError("Discord indisponible")

    directory = make_session()
    failures = process_pending(settings, transcriber=FakeTranscriber(), publisher=BrokenPublisher())

    assert failures == 1
    assert not (directory / ".published").exists()
    assert (directory / "audio").exists()  # rien n'est perdu


def test_progress_is_logged_every_30_seconds_and_at_the_end(
    settings: Settings, make_session: Callable[..., Path], caplog: pytest.LogCaptureFixture
) -> None:
    directory = make_session(segments={"111": [0, 10, 20, 30, 40]})
    segments = list_segments(load_session(directory))
    ticks = iter([0, 10, 35, 40, 50, 80])  # départ, puis une valeur après chaque segment

    with caplog.at_level(logging.INFO, logger="scribe_transcriber.pipeline"):
        transcribe_segments(segments, FakeTranscriber(), clock=lambda: next(ticks))

    progress = [
        r.getMessage() for r in caplog.records if "prises de parole transcrites" in r.message
    ]
    assert progress == [
        "… 2 / 5 prises de parole transcrites (35 s écoulées)",
        "… 5 / 5 prises de parole transcrites (1 min 20 s écoulées)",
    ]


def test_webhook_payload(tmp_path: Path) -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return httpx.Response(200, json={"id": "1"})

    file_path = tmp_path / "t.md"
    file_path.write_text("# Chronique", encoding="utf-8")
    client = httpx.Client(transport=httpx.MockTransport(handler))

    WebhookPublisher("https://discord.invalid/api/webhooks/1/abc", client=client).publish(
        summary="Résumé", file_path=file_path, filename="chronique.md"
    )

    request = captured["request"]
    assert request.url.params["wait"] == "true"
    body = request.read()
    assert b'"allowed_mentions": {"parse": []}' in body
    assert b'filename="chronique.md"' in body


def test_webhook_error_hides_url(tmp_path: Path) -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(429)))
    file_path = tmp_path / "t.md"
    file_path.write_text("x", encoding="utf-8")

    with pytest.raises(PublishError) as excinfo:
        WebhookPublisher("https://discord.invalid/api/webhooks/1/secret", client=client).publish(
            summary="", file_path=file_path, filename="t.md"
        )
    assert "secret" not in str(excinfo.value)
