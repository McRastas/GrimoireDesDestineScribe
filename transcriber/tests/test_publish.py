"""Publication sur Discord : un message, un post de forum ou un fil, sans doublon."""

import json
from pathlib import Path

import httpx
import pytest

from scribe_transcriber.chronicle.publish import (
    MESSAGE_LIMIT,
    NOT_A_FORUM,
    SUPPRESS_NOTIFICATIONS,
    THREAD_EXISTS,
    Publication,
    PublishError,
    WebhookPublisher,
    split_messages,
)

WEBHOOK = "https://discord.invalid/api/webhooks/1/secret"


class FakeDiscord:
    """Faux Discord : un webhook dans un salon d'un type donné, et l'API du bot."""

    def __init__(self, channel_type: int = 0, *, thread_error: tuple[int, int] | None = None):
        self.channel_type = channel_type
        self.thread_error = thread_error  # (statut HTTP, code) renvoyé à l'ouverture du fil
        self.requests: list[httpx.Request] = []
        self.delivered: list[dict[str, object]] = []  # messages reçus par Discord
        self.next_id = 100
        self.fail_after: int | None = None  # coupe la connexion après n messages
        self.rate_limit_once = False

    def messages(self) -> list[dict[str, object]]:
        """Messages envoyés par le webhook (refusés compris), dans l'ordre."""
        return [
            {**_payload(request), "thread_id": request.url.params.get("thread_id")}
            for request in self.requests
            if request.method == "POST" and "webhooks" in request.url.path
        ]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "GET" and "webhooks" in path:
            return httpx.Response(200, json={"channel_id": "42"})
        if request.method == "GET" and path.endswith("/channels/42"):
            return httpx.Response(200, json={"id": "42", "type": self.channel_type})
        if request.method == "POST" and path.endswith("/threads"):
            if self.thread_error is not None:
                status, code = self.thread_error
                return httpx.Response(status, json={"code": code, "message": "non"})
            return httpx.Response(201, json={"id": "777"})
        # Message par le webhook
        if self.rate_limit_once:
            self.rate_limit_once = False
            return httpx.Response(429, json={"retry_after": 0.5})
        if self.fail_after is not None and len(self.delivered) >= self.fail_after:
            raise httpx.ConnectError("coupure")
        payload = _payload(request)
        if "thread_name" in payload and self.channel_type not in (15, 16):
            return httpx.Response(400, json={"code": NOT_A_FORUM, "message": "pas un forum"})
        self.next_id += 1
        channel = str(self.next_id) if "thread_name" in payload else "42"
        channel = request.url.params.get("thread_id", channel)
        self.delivered.append(payload)
        return httpx.Response(200, json={"id": str(self.next_id), "channel_id": channel})


def _payload(request: httpx.Request) -> dict[str, object]:
    body = request.read()
    if request.headers.get("content-type", "").startswith("multipart/"):
        start = body.index(b'name="payload_json"')
        raw = body[body.index(b"\r\n\r\n", start) + 4 : body.index(b"\r\n--", start)]
        return json.loads(raw)
    return json.loads(body) if body else {}


def make_publisher(
    discord: FakeDiscord, *, mode: str = "auto", token: str | None = None
) -> WebhookPublisher:
    client = httpx.Client(transport=httpx.MockTransport(discord.handler))
    return WebhookPublisher(
        WEBHOOK, mode=mode, bot_token=token, client=client, sleep=lambda _: None
    )


@pytest.fixture
def publication(tmp_path: Path) -> Publication:
    story = tmp_path / "recit.md"
    story.write_text("# Chronique\n", encoding="utf-8")
    return Publication(
        title="Chronique du 21/12/2026 — COMPLOT",
        first="# Chronique\n\n## En bref\n\nIls entrèrent.",
        attachment=story,
        filename="chronique.md",
        followups=("## Scène 1\n\nRécit.", "## Scène 2\n\nSuite.", "## À retenir\n\n- Luskan"),
    )


def test_forum_post_then_messages_in_it(publication: Publication) -> None:
    discord = FakeDiscord(channel_type=15)
    make_publisher(discord, mode="forum").publish(publication)

    first, *rest = discord.messages()
    assert first["thread_name"] == "Chronique du 21/12/2026 — COMPLOT"
    assert first["allowed_mentions"] == {"parse": []}
    assert [m["content"] for m in rest] == list(publication.followups)
    assert {m["thread_id"] for m in rest} == {"101"}  # le post créé par le premier message
    assert all(int(str(m["flags"])) & SUPPRESS_NOTIFICATIONS for m in rest)


def test_text_channel_thread_opened_by_the_bot(publication: Publication) -> None:
    discord = FakeDiscord(channel_type=0)
    make_publisher(discord, token="jeton").publish(publication)  # auto : le type est demandé

    first, *rest = discord.messages()
    assert "thread_name" not in first
    opening = next(r for r in discord.requests if r.url.path.endswith("/threads"))
    assert opening.url.path.endswith("/channels/42/messages/101/threads")
    assert opening.headers["Authorization"] == "Bot jeton"
    assert json.loads(opening.read())["name"] == "Chronique du 21/12/2026 — COMPLOT"
    assert {m["thread_id"] for m in rest} == {"777"}
    assert len(rest) == 3


def test_auto_without_token_tries_forum_then_single_message(publication: Publication) -> None:
    discord = FakeDiscord(channel_type=0)
    make_publisher(discord).publish(publication)

    messages = discord.messages()
    # Essai en forum refusé par Discord, puis un seul message, sans fil
    assert "thread_name" in messages[0]
    assert len(messages) == 2
    assert "thread_name" not in messages[1]
    assert messages[1]["content"] == publication.first


def test_auto_finds_a_forum_without_token(publication: Publication) -> None:
    discord = FakeDiscord(channel_type=15)
    make_publisher(discord).publish(publication)
    assert len(discord.messages()) == 4


def test_missing_thread_permission_leaves_the_story_attached(
    publication: Publication, caplog: pytest.LogCaptureFixture
) -> None:
    discord = FakeDiscord(channel_type=0, thread_error=(403, 50013))
    make_publisher(discord, mode="fil", token="jeton").publish(publication)

    assert len(discord.messages()) == 1
    assert "Créer des fils publics" in caplog.text


def test_thread_already_opened_is_reused(publication: Publication) -> None:
    discord = FakeDiscord(channel_type=0, thread_error=(400, THREAD_EXISTS))
    make_publisher(discord, mode="fil", token="jeton").publish(publication)
    # Un fil ouvert sous un message porte l'identifiant du message
    assert {m["thread_id"] for m in discord.messages()[1:]} == {"101"}


def test_explicit_forum_mode_on_a_text_channel_fails(publication: Publication) -> None:
    with pytest.raises(PublishError, match=str(NOT_A_FORUM)):
        make_publisher(FakeDiscord(channel_type=0), mode="forum").publish(publication)


def test_single_message_mode(publication: Publication) -> None:
    discord = FakeDiscord(channel_type=15)
    make_publisher(discord, mode="fichier").publish(publication)
    assert len(discord.messages()) == 1


def test_interrupted_publication_resumes_without_duplicates(
    publication: Publication, tmp_path: Path
) -> None:
    progress = tmp_path / "publication.json"
    discord = FakeDiscord(channel_type=15)
    discord.fail_after = 2  # le premier message et un message du fil passent
    with pytest.raises(PublishError):
        make_publisher(discord, mode="forum").publish(publication, progress=progress)
    assert json.loads(progress.read_text(encoding="utf-8"))["sent"] == 1

    discord.fail_after = None
    make_publisher(discord, mode="forum").publish(publication, progress=progress)

    contents = [m["content"] for m in discord.delivered]
    assert contents == [publication.first, *publication.followups]


def test_rate_limit_is_respected(publication: Publication) -> None:
    discord = FakeDiscord(channel_type=15)
    discord.rate_limit_once = True
    waits: list[float] = []
    client = httpx.Client(transport=httpx.MockTransport(discord.handler))
    WebhookPublisher(WEBHOOK, mode="forum", client=client, sleep=waits.append).publish(publication)
    assert 0.5 in waits
    assert len(discord.messages()) == 5  # 4 publiés, dont le premier redemandé


def test_errors_never_show_the_webhook_address(publication: Publication) -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    with pytest.raises(PublishError) as excinfo:
        WebhookPublisher(WEBHOOK, mode="fichier", client=client).publish(publication)
    assert "secret" not in str(excinfo.value)


def test_split_keeps_the_summary_with_the_head_and_groups_short_sections() -> None:
    markdown = (
        "# Chronique\n\n- De 18:07 à 21:12\n\n## En bref\n\nRésumé.\n\n"
        "## Scène 1 (18:07 – 18:22)\n\nRécit un.\n\n## Scène 2 (18:22 – 18:40)\n\nRécit deux.\n"
    )
    messages = split_messages(markdown)
    assert messages[0].startswith("# Chronique") and messages[0].endswith("Résumé.")
    # Deux scènes courtes partagent un message, chacune avec son titre
    assert messages[1] == (
        "## Scène 1 (18:07 – 18:22)\n\nRécit un.\n\n## Scène 2 (18:22 – 18:40)\n\nRécit deux."
    )


def test_split_never_cuts_a_section_that_fits_alone() -> None:
    scene = "## Scène {}\n\n" + "Une phrase du récit. " * 50
    markdown = "# Titre\n\n## En bref\n\nCourt.\n\n" + "\n\n".join(scene.format(n) for n in (1, 2))
    _head, *rest = split_messages(markdown)
    assert [message.split("\n")[0] for message in rest] == ["## Scène 1", "## Scène 2"]


def test_split_cuts_long_sections_between_paragraphs_then_sentences() -> None:
    paragraph = "Une phrase du récit, assez longue pour peser. " * 30
    markdown = f"# Titre\n\n## En bref\n\nCourt.\n\n## Scène\n\n{paragraph}\n\n{paragraph}"
    messages = split_messages(markdown)
    assert all(len(message) <= MESSAGE_LIMIT for message in messages)
    # Rien n'est perdu, aucun mot n'est coupé
    assert " ".join(" ".join(messages).split()) == " ".join(markdown.split())
    assert all(not message.startswith(("e ", "ne ")) for message in messages[1:])
