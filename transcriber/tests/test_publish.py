from pathlib import Path

import httpx
import pytest

from scribe_transcriber.chronicle.publish import PublishError, WebhookPublisher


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
