from datetime import timedelta
from pathlib import Path

import pytest

from scribe_transcriber.config import ConfigError, Settings


def test_defaults(tmp_path: Path) -> None:
    settings = Settings.from_env({"SCRIBE_DATA_DIR": str(tmp_path)})
    assert settings.whisper_model == "large-v3-turbo"
    assert settings.whisper_threads == 4
    assert settings.whisper_beam_size == 1
    assert settings.webhook_url is None
    assert settings.keep_audio is False
    assert settings.normalize_volume is True
    assert settings.merge_gap == timedelta(seconds=4)
    assert settings.glossary == ()
    assert settings.block_minutes == 5


def test_glossary_file(tmp_path: Path) -> None:
    (tmp_path / "glossaire.txt").write_text(
        "# Lieux\nFaerûn\n\nLuskan\n# Personnages\nDrizzt\n", encoding="utf-8"
    )
    settings = Settings.from_env({"SCRIBE_DATA_DIR": str(tmp_path)})
    assert settings.glossary == ("Faerûn", "Luskan", "Drizzt")


def test_block_minutes_zero_means_one_line_per_utterance(tmp_path: Path) -> None:
    settings = Settings.from_env({"SCRIBE_DATA_DIR": str(tmp_path), "SCRIBE_BLOCK_MINUTES": "0"})
    assert settings.block_minutes == 0


@pytest.mark.parametrize(
    "env",
    [
        {"SCRIBE_WHISPER_THREADS": "zéro"},
        {"SCRIBE_WHISPER_THREADS": "0"},
        {"SCRIBE_KEEP_AUDIO": "peut-être"},
        {"TZ": "Europe/Atlantide"},
        {"SCRIBE_BLOCK_MINUTES": "cinq"},
        {"SCRIBE_BLOCK_MINUTES": "-1"},
        {"SCRIBE_BLOCK_MINUTES": "181"},
        {"SCRIBE_PUBLISH_MODE": "pigeon"},
        {"SCRIBE_NARRATION_URL": "ftp://pc-salon/v1", "SCRIBE_NARRATION_MODEL": "qwen3:8b"},
        {"SCRIBE_NARRATION_URL": "http://pc-salon:1234/v1"},  # sans modèle
        {
            "SCRIBE_NARRATION_URL": "http://pc-salon:1234/v1",
            "SCRIBE_NARRATION_MODEL": "qwen3:8b",
            "SCRIBE_NARRATION_CONTEXT_TOKENS": "1024",
        },
    ],
)
def test_invalid_values(tmp_path: Path, env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({"SCRIBE_DATA_DIR": str(tmp_path), **env})


def test_narration_is_off_without_an_address(tmp_path: Path) -> None:
    settings = Settings.from_env({"SCRIBE_DATA_DIR": str(tmp_path)})
    assert settings.narration is None
    assert settings.publish_mode == "auto"
    assert settings.discord_token is None


def test_narration_settings(tmp_path: Path) -> None:
    (tmp_path / "campagne.md").write_text("Meneur : Rasta\nOhko joue Tharaxus", encoding="utf-8")
    settings = Settings.from_env(
        {
            "SCRIBE_DATA_DIR": str(tmp_path),
            "SCRIBE_NARRATION_URL": "http://192.168.1.20:1234/v1/",
            "SCRIBE_NARRATION_MODEL": "ministral-8b",
            "SCRIBE_PUBLISH_MODE": "Forum",
            "DISCORD_TOKEN": " jeton ",
        }
    )
    assert settings.narration is not None
    assert settings.narration.url == "http://192.168.1.20:1234/v1"  # sans « / » final
    assert settings.narration.model == "ministral-8b"
    assert settings.narration.context_tokens == 4096  # réglage par défaut d'Ollama
    assert settings.narration.campaign == "Meneur : Rasta\nOhko joue Tharaxus"
    assert settings.publish_mode == "forum"
    assert settings.discord_token == "jeton"


def test_long_campaign_is_cut(tmp_path: Path) -> None:
    (tmp_path / "campagne.md").write_text("x" * 10_000, encoding="utf-8")
    settings = Settings.from_env(
        {
            "SCRIBE_DATA_DIR": str(tmp_path),
            "SCRIBE_NARRATION_URL": "http://127.0.0.1:11434/v1",
            "SCRIBE_NARRATION_MODEL": "qwen3:8b",
        }
    )
    assert settings.narration is not None
    assert len(settings.narration.campaign) == 4000
