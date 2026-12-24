"""Faux audio, faux Whisper, faux détecteur de voix : testent toute la chaîne sans modèle
ni vrai fichier audio.

Chaque joueur a une « voix » reconnaissable : une valeur constante dans le tableau audio.
Le faux transcripteur renvoie une phrase par plage non silencieuse, à sa position exacte,
mot par mot, comme le ferait Whisper. Le faux détecteur y voit de la voix.
"""

from pathlib import Path

import numpy as np

from scribe_transcriber.audio import SAMPLE_RATE
from scribe_transcriber.chronicle import Publication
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
    """Garde ce qui aurait été publié : premier message (summary), fichier joint
    (content, filename), messages du fil (followups) et titre du fil (title)."""

    def __init__(self) -> None:
        self.published: list[dict[str, object]] = []

    def publish(self, publication: Publication, *, progress: Path | None = None) -> None:
        self.published.append(
            {
                "summary": publication.first,
                "content": publication.attachment.read_text(encoding="utf-8"),
                "filename": publication.filename,
                "followups": publication.followups,
                "title": publication.title,
            }
        )


class FakeLanguageModel:
    """Faux modèle de langage : répond à chaque demande de passage par un récit qui reprend
    la première réplique du passage, et à chaque demande de résumé par une phrase fixe.
    ``answers`` : réponses imposées, dans l'ordre, avant les réponses automatiques."""

    name = "faux-modele"

    def __init__(self, answers: list[str] | None = None, *, distinct_titles: bool = False) -> None:
        self.answers = list(answers or [])
        self.prompts: list[str] = []
        # Par défaut, le même titre à chaque passage : la scène continue (et fusionne)
        self.distinct_titles = distinct_titles

    def complete(self, system: str, prompt: str, *, max_tokens: int) -> str:
        self.prompts.append(prompt)
        if self.answers:
            return self.answers.pop(0)
        if prompt.startswith("Voici, dans l'ordre"):
            return "Les aventuriers sont entrés dans la taverne."
        first = next(line for line in prompt.splitlines() if line.startswith("["))
        spoken = first.split(" : ", 1)[1]
        title = f"À la taverne {first[1:6]}" if self.distinct_titles else "À la taverne"
        return (
            f"TITRE : {title}\n"
            f"RÉCIT :\nLe meneur annonça : {spoken}\n"
            f"RÉPLIQUES :\n- « {spoken.rstrip('.')} » — Le meneur\n"
            "À RETENIR :\n- La taverne du Poney\n"
            "HORS-JEU :\n(rien)"
        )
