"""Publication de la chronique sur Discord par webhook.

Un webhook suffit pour publier : le transcripteur n'a pas besoin du jeton du bot
ni de rester connecté à Discord.
"""

import json
import logging
from pathlib import Path
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)


class Publisher(Protocol):
    def publish(self, *, summary: str, file_path: Path, filename: str) -> None: ...


class PublishError(RuntimeError):
    """Discord a refusé la publication ; la session sera retentée au prochain passage."""


class WebhookPublisher:
    def __init__(
        self,
        webhook_url: str,
        *,
        username: str = "Le Scribe",
        client: httpx.Client | None = None,
    ) -> None:
        self._url = webhook_url
        self._username = username
        # Client injectable : les tests passent un faux transport, sans réseau
        self._client = client or httpx.Client(timeout=30)

    def publish(self, *, summary: str, file_path: Path, filename: str) -> None:
        payload = {
            "content": summary,
            "username": self._username,
            "allowed_mentions": {"parse": []},  # aucune notification @ involontaire
            "attachments": [{"id": 0, "filename": filename}],
        }
        files = {"files[0]": (filename, file_path.read_bytes(), "text/markdown")}
        try:
            response = self._client.post(
                self._url,
                params={"wait": "true"},
                data={"payload_json": json.dumps(payload)},
                files=files,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            # On ne journalise jamais l'adresse du webhook : elle vaut un mot de passe
            reason = type(exc).__name__
            raise PublishError(f"Échec de la publication sur Discord : {reason}") from None
        logger.info("Chronique publiée sur Discord (%s)", filename)
