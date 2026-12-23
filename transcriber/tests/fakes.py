"""Faux audio, faux Whisper, faux détecteur de voix : testent toute la chaîne sans modèle
ni vrai fichier audio.

Chaque joueur a une « voix » reconnaissable : une valeur constante dans le tableau audio.
Le faux transcripteur renvoie une phrase par plage non silencieuse, à sa position exacte,
mot par mot, comme le ferait Whisper. Le faux détecteur y voit de la voix.
"""

from pathlib import Path

import numpy as np

from scribe_transcriber.audio import SAMPLE_RATE
from scribe_transcriber.models import TimedText, Word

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


def split_words(text: str, start: float, end: float) -> tuple[Word, ...]:
    """Les mots de la phrase se partagent sa durée à parts égales, avec leur espace de
    tête (« Vous », « entrez »…), comme les mots de faster-whisper."""
    tokens = text.split()
    step = (end - start) / len(tokens)
    return tuple(
        Word(start + index * step, start + (index + 1) * step, f" {token}")
        for index, token in enumerate(tokens)
    )


class FakeTranscriber:
    """``words=False`` : comme un Whisper qui ne donnerait pas le détail des mots."""

    def __init__(self, *, words: bool = True) -> None:
        self.calls = 0
        self.words = words

    def transcribe(self, audio: np.ndarray) -> list[TimedText]:
        self.calls += 1
        pieces = []
        for start, end in speech_runs(audio):
            text = LINES[float(audio[start])]
            begin, finish = start / SAMPLE_RATE, end / SAMPLE_RATE
            words = split_words(text, begin, finish) if self.words else ()
            pieces.append(TimedText(begin, finish, text, words))
        return pieces


class FakeActivityDetector:
    """Faux détecteur de voix : la voix, ce sont les plages non silencieuses."""

    def __init__(self) -> None:
        self.calls = 0

    def detect(self, samples: np.ndarray) -> list[tuple[float, float]]:
        self.calls += 1
        return [(start / SAMPLE_RATE, end / SAMPLE_RATE) for start, end in speech_runs(samples)]


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[dict[str, str]] = []

    def publish(self, *, summary: str, file_path: Path, filename: str) -> None:
        content = file_path.read_text(encoding="utf-8")
        self.published.append({"summary": summary, "content": content, "filename": filename})
