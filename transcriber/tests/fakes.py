"""Faux audio et faux Whisper : testent toute la chaîne sans modèle ni vrai fichier audio.

Chaque joueur a une « voix » reconnaissable : une valeur constante dans le tableau audio.
Le faux transcripteur renvoie une phrase par plage non silencieuse, à sa position exacte,
comme le ferait Whisper.
"""

from pathlib import Path

import numpy as np

from scribe_transcriber.models import TimedText
from scribe_transcriber.transcribe import SAMPLE_RATE

VOICES = {"111": 0.5, "222": 0.25, "333": 0.75}
LINES = {
    0.5: "Vous entrez dans la taverne.",
    0.25: "Euh, je lance un sort.",
    0.75: "Je surveille la porte.",
}
SEGMENT_SECONDS = 2


def fake_loader(path: Path) -> np.ndarray:
    """Deux secondes de « parole » par fichier, avec la voix du joueur (dossier parent)."""
    return np.full(SEGMENT_SECONDS * SAMPLE_RATE, VOICES[path.parent.name], dtype=np.float32)


def speech_runs(audio: np.ndarray) -> list[tuple[int, int]]:
    """Plages non silencieuses : (indice de début, indice de fin exclu)."""
    voiced = np.flatnonzero(audio)
    if voiced.size == 0:
        return []
    breaks = np.flatnonzero(np.diff(voiced) > 1)
    starts = np.r_[voiced[0], voiced[breaks + 1]]
    ends = np.r_[voiced[breaks], voiced[-1]] + 1
    return list(zip(starts.tolist(), ends.tolist(), strict=True))


class FakeTranscriber:
    def __init__(self) -> None:
        self.calls = 0

    def transcribe(self, audio: np.ndarray) -> list[TimedText]:
        self.calls += 1
        return [
            TimedText(start / SAMPLE_RATE, end / SAMPLE_RATE, LINES[float(audio[start])])
            for start, end in speech_runs(audio)
        ]


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[dict[str, str]] = []

    def publish(self, *, summary: str, file_path: Path, filename: str) -> None:
        content = file_path.read_text(encoding="utf-8")
        self.published.append({"summary": summary, "content": content, "filename": filename})
