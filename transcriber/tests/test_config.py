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
    ],
)
def test_invalid_values(tmp_path: Path, env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({"SCRIBE_DATA_DIR": str(tmp_path), **env})
