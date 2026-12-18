"""Mise à niveau du volume de chaque prise de parole avant la transcription.

Un joueur dont le micro est faible risque d'être en partie coupé par le filtre de
silence de Whisper, et moins bien reconnu. On ramène chaque prise de parole à un niveau
de parole commun, avec un gain plafonné (pour ne pas faire du bruit de fond une voix) et
sans jamais saturer.

Le niveau est mesuré sur les seuls passages parlés, par tranches de 20 ms : les silences
(dont les pauses réinsérées par l'enregistreur) ne faussent pas la mesure.
"""

import logging
from collections import defaultdict
from pathlib import Path

import numpy as np

from .batching import AudioLoader
from .transcribe import SAMPLE_RATE

logger = logging.getLogger(__name__)

TARGET_DBFS = -20.0  # niveau de parole visé, courant pour la voix enregistrée
MAX_GAIN_DB = 20.0  # au plus 10 fois plus fort : au-delà, on amplifierait surtout du bruit
PEAK_LIMIT = 0.95  # jamais de saturation
SILENCE_FLOOR_DBFS = -50.0  # en dessous, une tranche de 20 ms est considérée silencieuse
_FRAME = SAMPLE_RATE * 20 // 1000  # 320 échantillons = 20 ms


def _dbfs(amplitude: float) -> float:
    return 20.0 * float(np.log10(amplitude))


def speech_level_dbfs(audio: np.ndarray) -> float | None:
    """Niveau moyen des passages parlés, en décibels sous la pleine échelle.
    None si l'extrait est trop court ou entièrement silencieux."""
    count = len(audio) // _FRAME
    if count == 0:
        return None
    frames = audio[: count * _FRAME].astype(np.float64).reshape(count, _FRAME)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    active = rms[rms > 10 ** (SILENCE_FLOOR_DBFS / 20)]
    if active.size == 0:
        return None
    return _dbfs(float(np.sqrt(np.mean(active**2))))


def normalize_loudness(audio: np.ndarray) -> tuple[np.ndarray, float | None]:
    """Renvoie l'audio mis à niveau et son niveau de parole d'origine (None si silence)."""
    level = speech_level_dbfs(audio)
    if level is None:
        return audio, None
    gain = 10 ** (min(TARGET_DBFS - level, MAX_GAIN_DB) / 20)
    peak = float(np.max(np.abs(audio)))
    if peak > 0 and peak * gain > PEAK_LIMIT:
        gain = PEAK_LIMIT / peak
    return (audio * gain).astype(np.float32), level


class LevelingLoader:
    """Chargeur audio qui met chaque prise de parole à niveau, et retient le niveau
    d'origine de chaque joueur pour le journal (utile pour repérer un micro trop faible)."""

    def __init__(self, base: AudioLoader) -> None:
        self._base = base
        self._levels: dict[str, list[float]] = defaultdict(list)

    def __call__(self, path: Path) -> np.ndarray:
        audio, level = normalize_loudness(self._base(path))
        if level is not None:
            self._levels[path.parent.name].append(level)
        return audio

    def levels_by_speaker(self) -> dict[str, float]:
        """Niveau médian d'origine de chaque joueur, en décibels."""
        return {speaker: float(np.median(values)) for speaker, values in self._levels.items()}
