import json
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from scribe_transcriber.config import Settings

# 18/12/2026 à 20:00:00 heure de Paris (19:00 en temps universel)
SESSION_START_MS = 1_797_620_400_000


def write_session(
    data_dir: Path,
    session_id: str = "2026-12-18_19-00-00_42",
    *,
    participants: dict[str, str] | None = None,
    segments: dict[str, list[int]] | None = None,
) -> Path:
    """Crée un dossier de session comme le ferait l'enregistreur.
    ``segments`` : identifiant -> décalages de début en secondes."""
    directory = data_dir / "sessions" / session_id
    participants = participants or {"111": "Gaetan", "222": "Lyra"}
    segments = segments or {"111": [0, 10], "222": [5]}
    for user_id, offsets in segments.items():
        user_dir = directory / "audio" / user_id
        user_dir.mkdir(parents=True)
        for offset in offsets:
            (user_dir / f"{SESSION_START_MS + offset * 1000}.ogg").write_bytes(b"faux audio")
    session = {
        "schema_version": 1,
        "session_id": session_id,
        "guild_id": "1",
        "channel_id": "42",
        "channel_name": "Taverne",
        "text_channel_id": "7",
        "started_by": "111",
        "started_at": "2026-12-18T19:00:00.000Z",
        "ended_at": "2026-12-18T22:12:00.000Z",
        "end_reason": "command",
        "participants": participants,
    }
    (directory / "session.json").write_text(json.dumps(session), encoding="utf-8")
    return directory


@pytest.fixture
def make_session(tmp_path: Path) -> Callable[..., Path]:
    def factory(*args, **kwargs) -> Path:
        return write_session(tmp_path, *args, **kwargs)

    return factory


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path,
        webhook_url="https://discord.invalid/api/webhooks/1/abc",
        whisper_model="tiny",
        whisper_compute_type="int8",
        whisper_threads=1,
        whisper_beam_size=1,
        language="fr",
        glossary=(),
        merge_gap=timedelta(seconds=4),
        timezone=ZoneInfo("Europe/Paris"),
        keep_audio=False,
        normalize_volume=False,  # les faux sons des tests ont des valeurs exactes à préserver
        # Pas de vrai détecteur de voix : les tests qui en ont besoin passent le faux
        detect_speech=False,
    )
