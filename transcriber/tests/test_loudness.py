from pathlib import Path

import numpy as np
import pytest

from scribe_transcriber.audio import SAMPLE_RATE
from scribe_transcriber.audio.loudness import (
    MAX_GAIN_DB,
    PEAK_LIMIT,
    TARGET_DBFS,
    LevelingLoader,
    normalize_loudness,
    speech_level_dbfs,
)


def tone(level_dbfs: float, seconds: float = 1.0) -> np.ndarray:
    """Son pur de niveau efficace ``level_dbfs`` (crête = efficace fois racine de 2)."""
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    amplitude = 10 ** (level_dbfs / 20) * np.sqrt(2)
    return (amplitude * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def test_level_of_a_known_tone() -> None:
    assert speech_level_dbfs(tone(-30)) == pytest.approx(-30, abs=0.1)


def test_silences_do_not_lower_the_measured_level() -> None:
    # La même voix, avec une longue pause réinsérée au milieu
    with_pause = np.concatenate([tone(-30), np.zeros(2 * SAMPLE_RATE, np.float32), tone(-30)])
    assert speech_level_dbfs(with_pause) == pytest.approx(-30, abs=0.1)


def test_silence_is_left_untouched() -> None:
    silence = np.zeros(SAMPLE_RATE, dtype=np.float32)
    leveled, level = normalize_loudness(silence)
    assert level is None
    assert leveled is silence
    assert speech_level_dbfs(np.zeros(10, np.float32)) is None  # trop court


def test_quiet_voice_is_raised_to_target() -> None:
    leveled, level = normalize_loudness(tone(-32))
    assert level == pytest.approx(-32, abs=0.1)
    assert speech_level_dbfs(leveled) == pytest.approx(TARGET_DBFS, abs=0.1)
    assert leveled.dtype == np.float32


def test_loud_voice_is_lowered_to_target() -> None:
    leveled, _ = normalize_loudness(tone(-10))
    assert speech_level_dbfs(leveled) == pytest.approx(TARGET_DBFS, abs=0.1)


def test_gain_is_capped_so_background_noise_stays_noise() -> None:
    leveled, _ = normalize_loudness(tone(-48))
    assert speech_level_dbfs(leveled) == pytest.approx(-48 + MAX_GAIN_DB, abs=0.1)


def test_never_clips() -> None:
    # Voix faible avec un claquement très fort : le gain s'arrête avant la saturation
    audio = tone(-35)
    audio[100] = 0.5
    leveled, _ = normalize_loudness(audio)
    assert np.max(np.abs(leveled)) <= PEAK_LIMIT + 1e-6


def test_leveling_loader_reports_median_level_per_speaker() -> None:
    sounds = {"111": [-25, -27, -26], "222": [-38]}

    def fake_load(path: Path) -> np.ndarray:
        return tone(sounds[path.parent.name][int(path.stem)])

    loader = LevelingLoader(fake_load)
    for speaker, levels in sounds.items():
        for index in range(len(levels)):
            leveled = loader(Path(f"audio/{speaker}/{index}.ogg"))
            assert speech_level_dbfs(leveled) == pytest.approx(TARGET_DBFS, abs=0.1)

    assert loader.levels_by_speaker() == pytest.approx({"111": -26, "222": -38}, abs=0.1)
