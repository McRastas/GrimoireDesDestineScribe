"""Dialogue avec le modèle de langage local qui écrit le récit.

Le Scribe parle le format de requête que partagent les serveurs de modèles locaux :
LM Studio, Ollama et llama.cpp (``llama-server``) acceptent tous la même requête
``POST …/v1/chat/completions``. On passe de l'un à l'autre en changeant l'adresse
(SCRIBE_NARRATION_URL) et le nom du modèle (SCRIBE_NARRATION_MODEL).

**Le texte des parties ne quitte jamais le réseau local.** Avant le premier envoi, l'adresse
du serveur est vérifiée : elle doit désigner cette machine ou une machine du réseau local
(adresses privées, y compris un réseau privé virtuel comme Tailscale). Une adresse sur
internet est refusée, même configurée exprès : c'est ce que promet /ecoute-aide.
"""

import ipaddress
import logging
import re
import socket
import time
from collections.abc import Callable
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from ..config import NarrationSettings

logger = logging.getLogger(__name__)

# Peu de fantaisie : le récit doit coller à la transcription
TEMPERATURE = 0.3

# Espace d'adresses partagé (100.64.0.0/10) : celui des réseaux privés virtuels comme
# Tailscale, qui relient ses propres machines. Python ne le compte pas comme privé.
_SHARED_SPACE = ipaddress.ip_network("100.64.0.0/10")

# Certains modèles « réfléchissent » à voix haute avant de répondre : seule la réponse compte.
# Une réflexion jamais refermée (réponse coupée en pleine réflexion) est jetée entière.
_THINKING = re.compile(r"<think>.*?(?:</think>|\Z)", re.DOTALL | re.IGNORECASE)

THINKING_ADVICE = (
    "Le modèle a passé toute sa réponse à « réfléchir » avant d'écrire : choisis un modèle "
    "sans réflexion (Gemma 3, Mistral Small…), ou désactive la réflexion sur le serveur"
)

_RETRY_DELAY_SECONDS = 5.0

# Sur un réseau local, une connexion s'établit en une fraction de seconde : passé ce délai,
# la machine est éteinte ou un pare-feu avale la demande. Inutile d'attendre la réponse
# complète du modèle (SCRIBE_NARRATION_TIMEOUT_SECONDS) pour le savoir.
CONNECT_TIMEOUT_SECONDS = 10.0


class NarrationError(RuntimeError):
    """Le récit n'a pas pu être écrit : la session attend le passage suivant."""


class LanguageModel(Protocol):
    """Ce dont l'écriture du récit a besoin : une consigne, une demande, une réponse."""

    @property
    def name(self) -> str: ...

    def complete(self, system: str, prompt: str, *, max_tokens: int) -> str: ...


# Nom de machine → ses adresses IP (remplaçable dans les tests)
Resolver = Callable[[str], list[str]]


def resolve(host: str) -> list[str]:
    """Adresses IP d'un nom de machine, ou l'adresse elle-même."""
    return sorted({str(info[4][0]) for info in socket.getaddrinfo(host, None)})


def _ip(address: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """L'adresse IP, sans la zone qu'une adresse IPv6 peut porter (« fe80::1%eth0 »)."""
    return ipaddress.ip_address(address.split("%")[0])


def is_local_address(address: str) -> bool:
    """Cette machine, ou une machine du réseau local (ou d'un réseau privé virtuel) ?"""
    ip = _ip(address)
    if ip.version == 4 and ip in _SHARED_SPACE:
        return True
    return ip.is_loopback or ip.is_private or ip.is_link_local


def ensure_local(url: str, resolver: Resolver = resolve) -> list[str]:
    """Refuse toute adresse hors du réseau local (lève NarrationError).

    Renvoie les adresses IP de la machine, toutes vérifiées.
    """
    host = urlsplit(url).hostname
    if not host:
        raise NarrationError(f"Adresse du modèle invalide : {url}")
    try:
        addresses = resolver(host)
    except OSError:
        raise NarrationError(
            f"Machine du modèle introuvable ({host}) : est-elle allumée et sur le réseau ?"
        ) from None
    if not addresses or not all(is_local_address(address) for address in addresses):
        raise NarrationError(
            f"{host} n'est pas sur le réseau local : le Scribe n'envoie jamais le texte des "
            "parties sur internet (voir SCRIBE_NARRATION_URL)"
        )
    return addresses


class LocalModel:
    """Client du serveur de modèles local (LM Studio, Ollama, llama.cpp)."""

    def __init__(
        self,
        settings: NarrationSettings,
        *,
        client: httpx.Client | None = None,
        resolver: Resolver = resolve,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        # Client injectable : les tests passent un faux transport, sans réseau
        timeout = httpx.Timeout(settings.timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS)
        self._client = client or httpx.Client(timeout=timeout)
        self._resolver = resolver
        self._sleep = sleep
        self._addresses: list[str] = []  # vérifiées avant le premier envoi

    @property
    def name(self) -> str:
        return self._settings.model

    def complete(self, system: str, prompt: str, *, max_tokens: int) -> str:
        """Envoie la consigne et la demande, renvoie la réponse du modèle."""
        if not self._addresses:
            self._addresses = ensure_local(self._settings.url, self._resolver)
        response = self._post(
            {
                "model": self._settings.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "temperature": TEMPERATURE,
                "max_tokens": max_tokens,
                "stream": False,
            }
        )
        try:
            choice = response.json()["choices"][0]
            message = choice["message"]
            content = message.get("content") or ""
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise NarrationError("Réponse du modèle illisible") from None
        answer = _THINKING.sub("", content).strip()
        if choice.get("finish_reason") == "length":
            if not answer and (message.get("reasoning_content") or "<think>" in content.lower()):
                # La réflexion a pris toute la place : réessayer ne servirait à rien
                raise NarrationError(THINKING_ADVICE)
            logger.warning("Réponse du modèle coupée à %d jetons", max_tokens)
        return answer

    def _post(self, body: dict[str, object]) -> httpx.Response:
        url = f"{self._settings.url}/chat/completions"
        headers = {}
        if self._settings.api_key:
            headers["Authorization"] = f"Bearer {self._settings.api_key}"
        for attempt in (1, 2):
            try:
                response = self._client.post(url, json=body, headers=headers)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                # Personne au bout du fil. Attrapé avant TimeoutException, dont
                # ConnectTimeout hérite : sinon le message générique l'emporterait.
                if attempt == 1:
                    self._sleep(_RETRY_DELAY_SECONDS)
                    continue
                timed_out = isinstance(exc, httpx.ConnectTimeout)
                raise NarrationError(self._unreachable(timed_out=timed_out)) from None
            except httpx.TimeoutException:
                # Le modèle met trop longtemps à écrire : un nouvel essai durerait autant
                raise NarrationError(
                    f"Le modèle n'a pas répondu en {self._settings.timeout_seconds:.0f} s "
                    "(SCRIBE_NARRATION_TIMEOUT_SECONDS)"
                ) from None
            except httpx.TransportError as exc:
                # Liaison coupée en route (serveur arrêté, modèle déchargé…)
                if attempt == 1:
                    self._sleep(_RETRY_DELAY_SECONDS)
                    continue
                raise NarrationError(
                    f"Le serveur du modèle ne répond pas ({type(exc).__name__}) : "
                    "est-il lancé, et sa machine allumée ?"
                ) from None
            break
        if response.status_code == 404:
            raise NarrationError(
                "Le serveur du modèle répond 404 : l'adresse doit finir par /v1 "
                "(SCRIBE_NARRATION_URL), et le modèle doit exister (SCRIBE_NARRATION_MODEL)"
            )
        if response.is_error:
            detail = response.text.strip().replace("\n", " ")[:200]
            raise NarrationError(
                f"Le serveur du modèle a refusé la demande (HTTP {response.status_code}) : {detail}"
            )
        return response

    def _unreachable(self, *, timed_out: bool) -> str:
        """Pourquoi le serveur reste injoignable, avec la piste la plus probable."""
        parts = urlsplit(self._settings.url)
        host = parts.hostname or ""
        where = f"[{host}]" if ":" in host else host  # IPv6 entre crochets
        port = f":{parts.port}" if parts.port else ""
        where += port
        if self._addresses and all(_ip(address).is_loopback for address in self._addresses):
            # Dans un conteneur, « localhost » est le conteneur lui-même, pas la machine
            suggestion = f"{parts.scheme}://host.docker.internal{port}{parts.path}"
            return (
                f"Rien ne répond sur {where}. Si le Scribe tourne dans Docker (docker compose, "
                "scripts/), cette adresse désigne son conteneur, pas la machine : pour un "
                f"serveur installé sur la machine du Scribe, mets {suggestion} dans "
                "SCRIBE_NARRATION_URL"
            )
        if timed_out:
            which = f"le port {parts.port}" if parts.port else "ce port"
            return (
                f"{where} ne répond pas (rien en {CONNECT_TIMEOUT_SECONDS:.0f} s) : la machine "
                f"est-elle allumée, et son pare-feu laisse-t-il passer {which} ?"
            )
        return (
            f"Rien ne répond sur {where} : le serveur de modèles est-il lancé et ouvert au "
            "réseau local, et sa machine allumée ?"
        )
