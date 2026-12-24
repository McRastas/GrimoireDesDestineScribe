"""Publication de la chronique sur Discord, en un message ou dans un fil.

Le salon de publication est celui du webhook (SCRIBE_WEBHOOK_URL) : pour en changer, on
crée un webhook dans l'autre salon. La forme de la publication suit SCRIBE_PUBLISH_MODE :

- ``forum``   : salon forum (ou média) ; un post par partie, créé par le webhook lui-même ;
- ``fil``     : salon texte (ou d'annonces) ; le premier message dans le salon, puis un fil
  ouvert sous lui par le bot (son jeton DISCORD_TOKEN, et la permission « Créer des fils
  publics ») ;
- ``fichier`` : un seul message, avec le fichier joint ;
- ``auto`` (par défaut) : le type du salon décide. Avec le jeton du bot, le Scribe le
  demande à Discord ; sans lui, il essaie le forum, et se contente d'un seul message si
  Discord répond que le salon n'en est pas un.

Le premier message porte le fichier joint. Les suivants, publiés dans le fil, portent le
récit découpé (2 000 caractères au plus par message, voir ``split_messages``) ; sans fil,
le fichier joint suffit. Une publication coupée en route reprend là où elle s'était
arrêtée, sans doublon : l'avancement est noté dans un petit fichier (``progress``).

Aucune mention n'est jamais déclenchée (``allowed_mentions``), et les messages du fil
partent sans notification ni aperçu de lien.
"""

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

logger = logging.getLogger(__name__)

DISCORD_API = "https://discord.com/api/v10"
# Limite de Discord : 2 000 caractères par message. Marge pour les caractères qu'il
# compte double (émojis).
MESSAGE_LIMIT = 1900
THREAD_NAME_LIMIT = 100
# Fil ouvert sous un message : archivé après 7 jours sans activité
THREAD_ARCHIVE_MINUTES = 10080

# Drapeaux des messages : pas d'aperçu de lien, pas de notification
SUPPRESS_EMBEDS = 1 << 2
SUPPRESS_NOTIFICATIONS = 1 << 12

# Codes d'erreur de Discord dont on tient compte
NOT_A_FORUM = 220003  # « Webhooks can only create threads in forum channels »
THREAD_EXISTS = 160004  # un fil a déjà été ouvert sous ce message (même identifiant)

# Types de salon (champ « type » d'un salon Discord)
_FORUM_TYPES = {15, 16}  # forum, média
_THREADABLE_TYPES = {0, 5}  # texte, annonces

MAX_RATE_LIMIT_RETRIES = 5
MAX_RETRY_AFTER_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class Publication:
    """Ce qui est publié pour une session."""

    title: str
    """Nom du fil (post de forum, ou fil sous le premier message)."""
    first: str
    """Premier message, publié avec le fichier joint."""
    attachment: Path
    filename: str
    followups: tuple[str, ...] = ()
    """Messages suivants, publiés dans le fil quand il y en a un."""


class Publisher(Protocol):
    def publish(self, publication: Publication, *, progress: Path | None = None) -> None: ...


class PublishError(RuntimeError):
    """Discord a refusé la publication ; la session sera retentée au prochain passage."""


class DiscordError(PublishError):
    """Réponse d'erreur de Discord, avec son code (voir la documentation de Discord)."""

    def __init__(self, status: int, code: int | None, message: str) -> None:
        detail = f", code {code} : {message}" if code is not None else ""
        super().__init__(f"Discord a refusé la publication (HTTP {status}{detail})")
        self.status = status
        self.code = code


def split_messages(markdown: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    """Le récit en messages Discord.

    Le premier message reçoit le début du document et sa première section (le titre,
    l'en-tête et « En bref »). Les sections suivantes (titres « ## ») sont regroupées
    tant qu'elles tiennent dans un message, sans jamais couper une section qui tient
    seule. Une section trop longue est coupée entre deux paragraphes, sinon entre deux
    phrases, jamais au milieu d'un mot.
    """
    sections = [part.strip() for part in re.split(r"\n(?=## )", markdown.strip()) if part.strip()]
    if len(sections) >= 2 and len(sections[0]) + 2 + len(sections[1]) <= limit:
        sections[:2] = [f"{sections[0]}\n\n{sections[1]}"]
    if not sections:
        return []
    messages = _chunks(sections[0], limit)
    current = ""
    for section in sections[1:]:
        if len(section) > limit:
            if current:
                messages.append(current)
                current = ""
            messages += _chunks(section, limit)
        elif current and len(current) + 2 + len(section) <= limit:
            current = f"{current}\n\n{section}"
        else:
            if current:
                messages.append(current)
            current = section
    if current:
        messages.append(current)
    return messages


def _chunks(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts = text.split("\n\n")
    if len(parts) == 1:
        parts = re.split(r"(?<=[.!?…»])\s+", text)
    if len(parts) == 1:
        parts = text.split(" ")
    if len(parts) == 1:
        return [text[i : i + limit] for i in range(0, len(text), limit)]
    glue = "\n\n" if "\n\n" in text else " "
    chunks: list[str] = []
    current = ""
    for part in parts:
        candidate = f"{current}{glue}{part}" if current else part
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
        if len(part) <= limit:
            current = part
        else:
            *full, current = _chunks(part, limit)
            chunks += full
    if current:
        chunks.append(current)
    return chunks


class WebhookPublisher:
    """Publie par webhook ; le jeton du bot, facultatif, sert à ouvrir un fil dans un
    salon texte et à reconnaître le type du salon."""

    def __init__(
        self,
        webhook_url: str,
        *,
        mode: str = "auto",
        bot_token: str | None = None,
        username: str = "Le Scribe",
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        pause_seconds: float = 1.0,
    ) -> None:
        self._url = webhook_url
        self._mode = mode
        self._token = bot_token
        self._username = username
        # Client injectable : les tests passent un faux transport, sans réseau
        self._client = client or httpx.Client(timeout=30)
        self._sleep = sleep
        self._pause = pause_seconds

    def publish(self, publication: Publication, *, progress: Path | None = None) -> None:
        state = _load_progress(progress)
        if "message_id" not in state:
            state = self._send_first(publication)
            _save_progress(progress, state)
        if publication.followups and state["mode"] == "fil" and "thread_id" not in state:
            thread_id = self._open_thread(state, publication.title)
            if thread_id is None:
                state["mode"] = "fichier"
            else:
                state["thread_id"] = thread_id
            _save_progress(progress, state)
        if state["mode"] in ("forum", "fil"):
            for index in range(int(state.get("sent", 0)), len(publication.followups)):
                self._sleep(self._pause)  # Discord limite le rythme des messages
                self._execute(
                    {
                        "content": publication.followups[index],
                        "flags": SUPPRESS_EMBEDS | SUPPRESS_NOTIFICATIONS,
                    },
                    thread_id=state["thread_id"],
                )
                state["sent"] = index + 1
                _save_progress(progress, state)
        where = {"forum": "post de forum", "fil": "fil", "fichier": "message"}[state["mode"]]
        logger.info("Chronique publiée sur Discord (%s, %s)", publication.filename, where)

    # --- Premier message ---

    def _send_first(self, publication: Publication) -> dict[str, Any]:
        mode = self._detect() if self._mode == "auto" else self._mode
        if mode in (None, "forum"):
            try:
                message = self._send_with_file(publication, thread_name=publication.title)
            except DiscordError as exc:
                if exc.code != NOT_A_FORUM or mode == "forum":
                    raise
                mode = "fil" if self._token else "fichier"
                logger.info("Le salon du webhook n'est pas un forum : publication en %s", mode)
            else:
                # Dans un forum, le salon du premier message est le post lui-même
                return _state("forum", message, thread_id=str(message["channel_id"]))
        message = self._send_with_file(publication)
        return _state(str(mode), message)

    def _send_with_file(
        self, publication: Publication, *, thread_name: str | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "content": publication.first,
            "flags": SUPPRESS_EMBEDS,
            "attachments": [{"id": 0, "filename": publication.filename}],
        }
        if thread_name is not None:
            payload["thread_name"] = thread_name[:THREAD_NAME_LIMIT]
        file = (publication.filename, publication.attachment.read_bytes(), "text/markdown")
        return self._execute(payload, files={"files[0]": file})

    def _detect(self) -> str | None:
        """Mode d'après le type du salon (jeton du bot nécessaire), ou None si inconnu."""
        if not self._token:
            return None
        try:
            webhook = self._request("GET", self._url).json()
            channel = self._bot_request("GET", f"/channels/{webhook['channel_id']}").json()
        except (PublishError, ValueError, KeyError, TypeError):
            logger.info("Type du salon inconnu : essai en forum, puis en message")
            return None
        kind = channel.get("type")
        if kind in _FORUM_TYPES:
            return "forum"
        return "fil" if kind in _THREADABLE_TYPES else "fichier"

    # --- Fil sous le premier message (salon texte) ---

    def _open_thread(self, state: dict[str, Any], title: str) -> str | None:
        """Ouvre le fil sous le premier message ; None si le bot ne le peut pas."""
        if not self._token:
            logger.warning(
                "Pas de fil sans le jeton du bot (DISCORD_TOKEN) : le récit reste en pièce jointe"
            )
            return None
        path = f"/channels/{state['channel_id']}/messages/{state['message_id']}/threads"
        body = {"name": title[:THREAD_NAME_LIMIT], "auto_archive_duration": THREAD_ARCHIVE_MINUTES}
        try:
            return str(self._bot_request("POST", path, json=body).json()["id"])
        except DiscordError as exc:
            if exc.code == THREAD_EXISTS:
                # Un fil ouvert sous un message porte l'identifiant de ce message
                return str(state["message_id"])
            if exc.status == 403:
                logger.warning(
                    "Le bot ne peut pas ouvrir de fil dans ce salon (permission « Créer des "
                    "fils publics » ?) : le récit reste en pièce jointe"
                )
                return None
            raise

    # --- Requêtes ---

    def _execute(
        self,
        payload: dict[str, Any],
        *,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        """Envoie un message par le webhook et renvoie le message créé."""
        payload = {**payload, "username": self._username, "allowed_mentions": {"parse": []}}
        params = {"wait": "true"}
        if thread_id is not None:
            params["thread_id"] = thread_id
        if files:
            response = self._request(
                "POST",
                self._url,
                params=params,
                data={"payload_json": json.dumps(payload)},
                files=files,
            )
        else:
            response = self._request("POST", self._url, params=params, json=payload)
        return response.json()

    def _bot_request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = {"Authorization": f"Bot {self._token}"}
        return self._request(method, f"{DISCORD_API}{path}", headers=headers, **kwargs)

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Requête vers Discord, en attendant quand il demande de ralentir (429)."""
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.HTTPError as exc:
                # On ne journalise jamais l'adresse du webhook ni le jeton : ils valent
                # des mots de passe
                raise PublishError(
                    f"Échec de la publication sur Discord : {type(exc).__name__}"
                ) from None
            if response.status_code == 429 and attempt < MAX_RATE_LIMIT_RETRIES:
                self._sleep(_retry_after(response))
                continue
            if response.is_error:
                raise _discord_error(response)
            return response
        raise PublishError("Discord demande de ralentir, sans fin")  # pragma: no cover


def _state(mode: str, message: dict[str, Any], **extra: str) -> dict[str, Any]:
    return {
        "mode": mode,
        "message_id": str(message["id"]),
        "channel_id": str(message["channel_id"]),
        "sent": 0,
        **extra,
    }


def _retry_after(response: httpx.Response) -> float:
    try:
        seconds = float(response.json().get("retry_after", 1.0))
    except (ValueError, AttributeError):
        seconds = float(response.headers.get("Retry-After", 1.0))
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def _discord_error(response: httpx.Response) -> DiscordError:
    try:
        body = response.json()
    except ValueError:
        body = {}
    code = body.get("code") if isinstance(body, dict) else None
    message = str(body.get("message", "")) if isinstance(body, dict) else ""
    return DiscordError(response.status_code, code if isinstance(code, int) else None, message)


def _load_progress(progress: Path | None) -> dict[str, Any]:
    if progress is None or not progress.exists():
        return {}
    try:
        state = json.loads(progress.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("%s illisible : publication reprise depuis le début", progress.name)
        return {}
    return state if isinstance(state, dict) else {}


def _save_progress(progress: Path | None, state: dict[str, Any]) -> None:
    """Écriture atomique : un arrêt brutal ne laisse jamais un fichier à moitié écrit."""
    if progress is None:
        return
    tmp = progress.with_name(f"{progress.name}.tmp")
    tmp.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
    tmp.replace(progress)
