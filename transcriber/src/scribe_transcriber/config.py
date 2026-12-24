"""Configuration lue depuis les variables d'environnement.

Tout est validé au démarrage : une erreur de configuration doit faire échouer
le lancement tout de suite, pas au milieu d'une nuit de transcription.
"""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

_TRUE_VALUES = frozenset({"1", "true", "yes", "oui", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "non", "off", ""})


# Où publier, selon le salon du webhook (voir chronicle/publish.py)
PUBLISH_MODES = ("auto", "forum", "fil", "fichier")

# Au-delà, le contexte de campagne est coupé : il doit laisser de la place à la partie
MAX_CAMPAIGN_CHARS = 4000


class ConfigError(ValueError):
    """Variable d'environnement absente ou invalide."""


@dataclass(frozen=True, slots=True)
class NarrationSettings:
    """Le récit écrit par un modèle de langage local (voir narration/).

    ``url`` : adresse du serveur de modèles, au format commun à LM Studio, Ollama et
    llama.cpp, par exemple ``http://192.168.1.20:1234/v1``. Elle doit rester sur le réseau
    local : le client le vérifie avant chaque récit.
    """

    url: str
    model: str
    api_key: str | None = None
    # Fenêtre de contexte réglée sur le serveur, en jetons : les passages envoyés y tiennent
    context_tokens: int = 4096
    timeout_seconds: float = 900.0
    # Contexte de campagne écrit par le meneur (data/campagne.md) : qui joue qui, le ton…
    campaign: str = ""


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path
    webhook_url: str | None
    whisper_model: str
    whisper_compute_type: str
    whisper_threads: int
    whisper_beam_size: int
    language: str
    glossary: tuple[str, ...]
    # Pause au-delà de laquelle deux phrases d'un même joueur sont toujours séparées
    merge_gap: timedelta
    timezone: ZoneInfo
    keep_audio: bool
    normalize_volume: bool
    # Tranches de la chronique, en minutes ; 0 = pas de tranches
    block_minutes: int = 5
    # Détecter la voix sur chaque piste : vrais chevauchements, voix non transcrite signalée
    detect_speech: bool = True
    # Récit par un modèle de langage local ; None : la transcription est publiée telle quelle
    narration: NarrationSettings | None = None
    # Forme de la publication : auto, forum, fil ou fichier (voir chronicle/publish.py)
    publish_mode: str = "auto"
    # Jeton du bot : facultatif, pour ouvrir un fil dans un salon texte
    discord_token: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        """Construit la configuration. ``env`` permet de passer un dictionnaire dans les tests."""
        env = os.environ if env is None else env
        data_dir = Path(env.get("SCRIBE_DATA_DIR", "/data"))
        glossary_file = Path(env.get("SCRIBE_GLOSSARY_FILE", str(data_dir / "glossaire.txt")))

        return cls(
            data_dir=data_dir,
            webhook_url=env.get("SCRIBE_WEBHOOK_URL", "").strip() or None,
            whisper_model=env.get("SCRIBE_WHISPER_MODEL", "large-v3-turbo"),
            whisper_compute_type=env.get("SCRIBE_WHISPER_COMPUTE_TYPE", "int8"),
            whisper_threads=_positive_int(env, "SCRIBE_WHISPER_THREADS", 4),
            whisper_beam_size=_positive_int(env, "SCRIBE_WHISPER_BEAM_SIZE", 1),
            language=env.get("SCRIBE_LANGUAGE", "fr"),
            glossary=load_glossary(glossary_file),
            merge_gap=timedelta(seconds=_positive_float(env, "SCRIBE_MERGE_GAP_SECONDS", 4.0)),
            timezone=_timezone(env.get("TZ", "Europe/Paris")),
            keep_audio=_boolean(env, "SCRIBE_KEEP_AUDIO", default=False),
            normalize_volume=_boolean(env, "SCRIBE_NORMALIZE_VOLUME", default=True),
            block_minutes=_int_in_range(env, "SCRIBE_BLOCK_MINUTES", 5, minimum=0, maximum=180),
            detect_speech=_boolean(env, "SCRIBE_DETECT_SPEECH", default=True),
            narration=_narration(env, data_dir),
            publish_mode=_choice(env, "SCRIBE_PUBLISH_MODE", PUBLISH_MODES, default="auto"),
            discord_token=env.get("DISCORD_TOKEN", "").strip() or None,
        )


def _narration(env: Mapping[str, str], data_dir: Path) -> NarrationSettings | None:
    """Réglages du récit, ou None si SCRIBE_NARRATION_URL est vide."""
    url = env.get("SCRIBE_NARRATION_URL", "").strip().rstrip("/")
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError(
            f"SCRIBE_NARRATION_URL doit être une adresse http://…, par exemple "
            f"http://192.168.1.20:1234/v1 (reçu : {url!r})"
        )
    model = env.get("SCRIBE_NARRATION_MODEL", "").strip()
    if not model:
        raise ConfigError(
            "SCRIBE_NARRATION_MODEL est vide : le nom du modèle tel que le serveur le connaît"
        )
    campaign_file = Path(env.get("SCRIBE_CAMPAIGN_FILE", str(data_dir / "campagne.md")))
    return NarrationSettings(
        url=url,
        model=model,
        api_key=env.get("SCRIBE_NARRATION_API_KEY", "").strip() or None,
        context_tokens=_int_in_range(
            env, "SCRIBE_NARRATION_CONTEXT_TOKENS", 4096, minimum=2048, maximum=1_000_000
        ),
        timeout_seconds=_positive_float(env, "SCRIBE_NARRATION_TIMEOUT_SECONDS", 900.0),
        campaign=load_campaign(campaign_file),
    )


def load_campaign(path: Path) -> str:
    """Le contexte de campagne, tel que le meneur l'a écrit (vide si le fichier manque)."""
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8").strip()
    if len(text) > MAX_CAMPAIGN_CHARS:
        logger.warning(
            "%s dépasse %d caractères : seul le début est donné au modèle",
            path.name,
            MAX_CAMPAIGN_CHARS,
        )
        text = text[:MAX_CAMPAIGN_CHARS]
    return text


def _choice(env: Mapping[str, str], name: str, choices: tuple[str, ...], *, default: str) -> str:
    raw = env.get(name, "").strip().lower()
    if not raw:
        return default
    if raw not in choices:
        raise ConfigError(f"{name} doit valoir {', '.join(choices)} (reçu : {raw!r})")
    return raw


def load_glossary(path: Path) -> tuple[str, ...]:
    """Un terme par ligne ; les lignes vides et celles qui commencent par # sont ignorées."""
    if not path.is_file():
        return ()
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return tuple(line for line in lines if line and not line.startswith("#"))


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} doit être un entier (reçu : {raw!r})") from None
    if value <= 0:
        raise ConfigError(f"{name} doit être strictement positif (reçu : {value})")
    return value


def _int_in_range(
    env: Mapping[str, str], name: str, default: int, *, minimum: int, maximum: int
) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} doit être un entier (reçu : {raw!r})") from None
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} doit être entre {minimum} et {maximum} (reçu : {value})")
    return value


def _positive_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{name} doit être un nombre (reçu : {raw!r})") from None
    if value <= 0:
        raise ConfigError(f"{name} doit être strictement positif (reçu : {value})")
    return value


def _boolean(env: Mapping[str, str], name: str, *, default: bool) -> bool:
    raw = env.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ConfigError(f"{name} doit valoir true ou false (reçu : {raw!r})")


def _timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"Fuseau horaire inconnu : {name!r}") from None
