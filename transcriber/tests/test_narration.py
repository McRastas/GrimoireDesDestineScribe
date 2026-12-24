"""Le récit par un modèle de langage local : réseau local seulement, passages qui tiennent
dans la fenêtre, réponses lues avec tolérance, répliques vérifiées, noms à vérifier."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from fakes import FakeLanguageModel
from scribe_transcriber.config import NarrationSettings
from scribe_transcriber.models import SessionInfo, SpokenWord, Utterance
from scribe_transcriber.narration import (
    LocalModel,
    NarrationError,
    ensure_local,
    is_local_address,
    render_story,
    write_story,
)
from scribe_transcriber.narration.blocks import budget_chars, split_blocks
from scribe_transcriber.narration.checks import names_to_check, quote_found, vocabulary
from scribe_transcriber.narration.parsing import AnswerFormatError, parse_block_answer

PARIS = ZoneInfo("Europe/Paris")
T0 = datetime(2026, 12, 21, 17, 0, tzinfo=UTC)  # 18:00 à Paris
SETTINGS = NarrationSettings(url="http://192.168.1.20:1234/v1", model="ministral-8b")


def said(speaker: str, minute: float, text: str, **flags: bool) -> Utterance:
    start = T0 + timedelta(minutes=minute)
    end = start + timedelta(seconds=4)
    words = (SpokenWord(start, end, f" {text}"),)
    return Utterance(speaker, speaker, start, end, text, words=words, **flags)


# --- Réseau local seulement ---


@pytest.mark.parametrize(
    ("address", "local"),
    [
        ("127.0.0.1", True),
        ("192.168.1.20", True),
        ("10.0.0.5", True),
        ("172.17.0.1", True),  # passerelle Docker (host.docker.internal)
        ("100.101.102.103", True),  # réseau privé virtuel (Tailscale)
        ("::1", True),
        ("fd00::1", True),
        ("8.8.8.8", False),
        ("2606:4700::1111", False),
    ],
)
def test_local_addresses(address: str, local: bool) -> None:
    assert is_local_address(address) is local


def test_an_address_on_the_internet_is_refused() -> None:
    with pytest.raises(NarrationError, match="pas sur le réseau local"):
        ensure_local("https://api.exemple.com/v1", resolver=lambda _: ["93.184.216.34"])
    ensure_local("http://pc-salon:1234/v1", resolver=lambda _: ["192.168.1.30"])


def test_an_unknown_machine_is_explained() -> None:
    def unknown(host: str) -> list[str]:
        raise OSError("introuvable")

    with pytest.raises(NarrationError, match="allumée"):
        ensure_local("http://pc-salon:1234/v1", resolver=unknown)


def model_with(
    handler, settings: NarrationSettings = SETTINGS, addresses: tuple[str, ...] = ("192.168.1.20",)
) -> LocalModel:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LocalModel(
        settings, client=client, resolver=lambda _: list(addresses), sleep=lambda _: None
    )


def test_request_format_shared_by_local_servers() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        answer = "<think>Je réfléchis…</think>\nTITRE : Départ"
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    settings = NarrationSettings(url=SETTINGS.url, model="qwen3:8b", api_key="cle-locale")
    answer = model_with(handler, settings).complete("consigne", "demande", max_tokens=300)

    assert answer == "TITRE : Départ"  # la réflexion du modèle est retirée
    request = seen[0]
    assert str(request.url) == "http://192.168.1.20:1234/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer cle-locale"
    body = json.loads(request.read())
    assert body["model"] == "qwen3:8b"
    assert body["max_tokens"] == 300
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


@pytest.mark.parametrize(
    "message",
    [
        {"content": "", "reasoning_content": "Analysons la demande…"},  # réflexion à part
        {"content": "<think>Analysons la demande, puis…"},  # réflexion jamais refermée
    ],
)
def test_a_model_that_only_thinks_is_explained(message: dict[str, str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        choice = {"message": message, "finish_reason": "length"}
        return httpx.Response(200, json={"choices": [choice]})

    with pytest.raises(NarrationError, match="sans réflexion"):
        model_with(handler).complete("consigne", "demande", max_tokens=1000)


def test_server_errors_are_explained() -> None:
    with pytest.raises(NarrationError, match="/v1"):
        model_with(lambda _: httpx.Response(404)).complete("s", "p", max_tokens=10)


@pytest.mark.parametrize(
    ("url", "addresses", "error", "expected"),
    [
        # Refus : serveur arrêté, ou ouvert à son ordinateur seul
        ("http://192.168.1.20:1234/v1", ("192.168.1.20",), httpx.ConnectError, "réseau local"),
        # Aucune réponse : machine éteinte, ou pare-feu qui avale la demande
        ("http://192.168.1.20:1234/v1", ("192.168.1.20",), httpx.ConnectTimeout, "pare-feu"),
        # Dans Docker, localhost désigne le conteneur du Scribe, pas la machine
        (
            "http://localhost:1234/v1",
            ("127.0.0.1", "::1"),
            httpx.ConnectError,
            r"http://host\.docker\.internal:1234/v1",
        ),
    ],
)
def test_an_unreachable_server_is_explained(
    url: str, addresses: tuple[str, ...], error: type[httpx.TransportError], expected: str
) -> None:
    attempts: list[httpx.Request] = []

    def unreachable(request: httpx.Request) -> httpx.Response:
        attempts.append(request)
        raise error("injoignable")

    model = model_with(unreachable, NarrationSettings(url=url, model="gemma-3-12b"), addresses)
    with pytest.raises(NarrationError, match=expected):
        model.complete("s", "p", max_tokens=10)
    assert len(attempts) == 2  # un nouvel essai avant d'abandonner


# --- Passages ---


def test_blocks_fit_the_budget_and_skip_what_whisper_invented() -> None:
    interventions = [
        said("Rasta", minute, "Vous entrez dans la taverne du port.") for minute in range(12)
    ]
    interventions.append(said("Rasta", 12, "Merci d'avoir regardé", invented=True))
    blocks = split_blocks(interventions, PARIS, budget=200)

    assert all(len(block.text) <= 200 for block in blocks)
    assert sum(len(block.lines) for block in blocks) == 12  # la phrase inventée est écartée
    assert blocks[0].lines[0] == "[18:00:00] Rasta : Vous entrez dans la taverne du port."


def test_blocks_last_twenty_minutes_at_most() -> None:
    interventions = [said("Rasta", minute, "Silence.") for minute in range(0, 50, 5)]
    blocks = split_blocks(interventions, PARIS, budget=100_000)
    assert [len(block.lines) for block in blocks] == [4, 4, 2]


def test_budget_shrinks_with_the_window() -> None:
    assert budget_chars(4096, 3000, 1000) < budget_chars(8192, 3000, 1000)
    assert budget_chars(2048, 9000, 1000) < 0  # contexte trop long pour la fenêtre


# --- Lecture des réponses ---


def test_answer_is_read_with_tolerance() -> None:
    story = parse_block_answer(
        "**TITRE :** L'arrivée à Luskan\n"
        "**RECIT :**\nLes aventuriers entrèrent dans la ville.\n\nLa pluie tombait.\n"
        '**RÉPLIQUES :**\n• « Halte ! » — Le garde\n- "Nous venons en paix" – Harmo\n'
        "**À RETENIR :**\n- Le garde de la porte nord\n"
        "**HORS JEU :**\n(rien)"
    )
    assert story.title == "L'arrivée à Luskan"
    assert story.story == "Les aventuriers entrèrent dans la ville.\n\nLa pluie tombait."
    assert story.quotes == (("Halte !", "Le garde"), ("Nous venons en paix", "Harmo"))
    assert story.notes == ("Le garde de la porte nord",)
    assert story.offgame == ()


def test_offgame_passage_has_no_story() -> None:
    story = parse_block_answer(
        "TITRE : Pause\nRÉCIT :\n(aucun)\nRÉPLIQUES :\n(aucune)\nÀ RETENIR :\n(rien)\n"
        "HORS-JEU :\n- Prochaine partie samedi"
    )
    assert story.story is None
    assert story.offgame == ("Prochaine partie samedi",)


def test_answer_without_title_or_story_is_refused() -> None:
    with pytest.raises(AnswerFormatError):
        parse_block_answer("Bien sûr ! Voici un résumé de la scène.")


# --- Contrôles ---


def test_quotes_must_be_found_word_for_word() -> None:
    spoken = "Halte, qui va là ?\nNous venons en paix."
    assert quote_found("Halte ! Qui va là", spoken)  # ponctuation et majuscules mises à part
    assert not quote_found("Rendez-vous ou mourez", spoken)


def test_unknown_names_are_flagged() -> None:
    known = vocabulary(["vous entrez à luskan avec harmo", "Tharaxus"])
    text = "Harmo et Tharaxus rejoignirent Xanathar à Luskan.\n- Bregan, le passeur"
    # Les noms inconnus de tout ce que le modèle a lu, y compris en tête de puce
    assert names_to_check(text, known) == ["Xanathar", "Bregan"]


# --- Le récit entier ---


def test_story_is_written_passage_by_passage(tmp_path: Path) -> None:
    interventions = [
        said("Rasta", 0, "Vous entrez dans la taverne."),
        said("Ohko", 1, "Je commande une bière."),
        said("Rasta", 30, "Le tavernier vous regarde."),  # passage suivant (20 min au plus)
    ]
    model = FakeLanguageModel()
    story = write_story(
        interventions,
        settings=SETTINGS,
        glossary=("Luskan",),
        participants=["Rasta", "Ohko"],
        tz=PARIS,
        model=model,
    )

    # Même titre pour les deux passages : la scène continue, une seule scène
    [scene] = story.scenes
    assert (scene.start, scene.end) == (interventions[0].start, interventions[2].end)
    assert scene.story.count("Le meneur annonça") == 2
    assert scene.quotes == (
        ("Vous entrez dans la taverne", "Le meneur"),
        ("Le tavernier vous regarde", "Le meneur"),
    )
    assert story.summary == "Les aventuriers sont entrés dans la taverne."
    assert story.notes == ("La taverne du Poney",)  # sans doublon
    # Le second passage reçoit la fin du récit précédent, et le titre de la scène
    assert "Le meneur annonça : Vous entrez dans la taverne." in model.prompts[1]
    assert "« À la taverne » : si ce passage la continue" in model.prompts[1]
    assert story.names_to_check == ("Poney",)  # lu nulle part : à vérifier


def test_a_new_title_starts_a_new_scene() -> None:
    interventions = [said("Rasta", 0, "Vous entrez."), said("Rasta", 30, "Vous sortez.")]
    story = write_story(
        interventions,
        settings=SETTINGS,
        glossary=(),
        participants=["Rasta"],
        tz=PARIS,
        model=FakeLanguageModel(distinct_titles=True),
    )
    assert [scene.title for scene in story.scenes] == ["À la taverne 18:00", "À la taverne 18:30"]


def test_invented_quotes_are_dropped_and_badly_formatted_answers_retried() -> None:
    model = FakeLanguageModel(
        [
            "Désolé, je ne peux pas.",  # hors format : redemandé
            "TITRE : Duel\nRÉCIT :\nUn duel éclata.\n"
            "RÉPLIQUES :\n- « En garde, misérable ! » — Ohko\n"
            "À RETENIR :\n(rien)\nHORS-JEU :\n(rien)",
        ]
    )
    story = write_story(
        [said("Ohko", 0, "Je tire mon épée.")],
        settings=SETTINGS,
        glossary=(),
        participants=["Ohko"],
        tz=PARIS,
        model=model,
    )
    assert story.dropped_quotes == 1
    assert story.scenes[0].quotes == ()
    assert "ne respectait pas le format" in model.prompts[1]


def test_two_unreadable_answers_stop_the_story() -> None:
    model = FakeLanguageModel(["Rien à voir.", "Toujours rien."])
    with pytest.raises(NarrationError, match="format"):
        write_story(
            [said("Ohko", 0, "Bonjour.")],
            settings=SETTINGS,
            glossary=(),
            participants=["Ohko"],
            tz=PARIS,
            model=model,
        )


def test_long_parties_are_summarized_in_steps() -> None:
    interventions = [
        said("Rasta", minute, "Une longue description. " * 30) for minute in range(0, 400, 20)
    ]
    model = FakeLanguageModel(distinct_titles=True)
    settings = NarrationSettings(url=SETTINGS.url, model="petit", context_tokens=2600)
    write_story(
        interventions, settings=settings, glossary=(), participants=["Rasta"], tz=PARIS, model=model
    )
    summaries = [p for p in model.prompts if p.startswith("Voici, dans l'ordre")]
    assert len(summaries) > 1  # résumés de groupes, puis résumé des résumés


def test_window_too_small_for_the_campaign_is_explained() -> None:
    settings = NarrationSettings(
        url=SETTINGS.url, model="petit", context_tokens=2048, campaign="Contexte. " * 400
    )
    with pytest.raises(NarrationError, match="SCRIBE_NARRATION_CONTEXT_TOKENS"):
        write_story(
            [said("Ohko", 0, "Bonjour.")],
            settings=settings,
            glossary=(),
            participants=[],
            tz=PARIS,
            model=FakeLanguageModel(),
        )


def test_document_layout(tmp_path: Path) -> None:
    session = SessionInfo(
        session_id="s",
        directory=tmp_path,
        guild_id="1",
        channel_id="2",
        channel_name="COMPLOT",
        started_at=T0,
        ended_at=T0 + timedelta(hours=3, minutes=5),
        end_reason="command",
        participants={"1": "Rasta", "2": "Ohko"},
        not_recorded=2,
    )
    story = write_story(
        [said("Rasta", 0, "Vous entrez dans la taverne.")],
        settings=SETTINGS,
        glossary=("Poney",),
        participants=["Rasta", "Ohko"],
        tz=PARIS,
        model=FakeLanguageModel(),
    )
    markdown = render_story(story, session, PARIS)

    assert markdown.startswith("# Chronique du 21/12/2026 — COMPLOT\n\n- De 18:00 à 21:05")
    assert "- Non enregistrés : 2 participants, absents du récit" in markdown
    assert "modèle de langage local (faux-modele)" in markdown
    assert "## En bref\n\nLes aventuriers sont entrés dans la taverne." in markdown
    assert "## À la taverne (18:00 – 18:00)" in markdown
    assert "> « Vous entrez dans la taverne » — Le meneur" in markdown
    assert "## À retenir\n\n- La taverne du Poney" in markdown
    assert markdown.rstrip().endswith("*Contrôle automatique : rien à signaler*")
