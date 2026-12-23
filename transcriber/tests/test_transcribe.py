import logging
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from scribe_transcriber.transcription.prompt import (
    BASE_PROMPT,
    PROMPT_MAX_TOKENS,
    build_initial_prompt,
    unique_terms,
)
from scribe_transcriber.transcription.whisper import ModelLoadError, WhisperTranscriber


def test_prompt_is_always_punctuated_even_without_glossary() -> None:
    prompt, used = build_initial_prompt(())
    assert prompt == BASE_PROMPT
    assert used == []
    assert any(mark in prompt for mark in ".!?")


def test_prompt_lists_glossary_terms() -> None:
    prompt, used = build_initial_prompt(("Faerûn", "Luskan"))
    assert prompt.startswith(BASE_PROMPT)
    assert prompt.endswith("Noms utilisés : Faerûn, Luskan.")
    assert used == ["Faerûn", "Luskan"]


def test_duplicates_are_removed_keeping_file_order() -> None:
    assert unique_terms(["Luskan", "  Padhiver ", "luskan", "", "Faerûn", "PADHIVER"]) == [
        "Luskan",
        "Padhiver",
        "Faerûn",
    ]


def test_only_the_first_terms_that_fit_are_kept() -> None:
    # Limite factice en mots : la phrase d'amorce, « Noms utilisés : » (3 mots), et 2 noms
    limit = len(BASE_PROMPT.split()) + 3 + 2

    def fits(prompt: str) -> bool:
        return len(prompt.split()) <= limit

    prompt, used = build_initial_prompt(["Tharaxus", "Akra", "Lift", "Rider", "Darvin"], fits)

    assert prompt.startswith(BASE_PROMPT)  # la phrase d'amorce n'est jamais sacrifiée
    assert used == ["Tharaxus", "Akra"]  # les premiers du fichier, dans l'ordre
    assert fits(prompt)


class FakeTokenizer:
    """Un jeton par mot : assez pour vérifier la logique de limite."""

    def encode(self, text: str, add_special_tokens: bool = True) -> SimpleNamespace:
        assert add_special_tokens is False
        return SimpleNamespace(ids=text.split())


class FakeWhisperModel:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        self.hf_tokenizer = FakeTokenizer()
        self.calls: list[dict[str, Any]] = []
        FakeWhisperModel.last = self

    def transcribe(self, _audio: np.ndarray, **options: Any) -> tuple[list[Any], None]:
        self.calls.append(options)
        return [], None


def test_long_glossary_is_cut_to_whisper_limit_and_reported(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import faster_whisper

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisperModel)
    glossary = [f"Nom{i}" for i in range(800)]
    transcriber = WhisperTranscriber(
        model_name="fr", compute_type="int8", threads=1, language="fr", glossary=glossary
    )

    with caplog.at_level(logging.INFO, logger="scribe_transcriber"):
        transcriber.transcribe(np.zeros(16_000, dtype=np.float32))

    sent = FakeWhisperModel.last.calls[0]["initial_prompt"]
    assert sent.startswith(BASE_PROMPT)
    assert len(sent.split()) <= PROMPT_MAX_TOKENS
    report = transcriber.glossary_report()
    assert report.used[0] == "Nom0"  # les premiers du fichier sont prioritaires
    assert report.ignored[-1] == "Nom799"
    assert len(report.used) + len(report.ignored) == 800
    assert report.tokens <= PROMPT_MAX_TOKENS
    assert any("Ignorés à partir de" in r.getMessage() for r in caplog.records)


def test_offline_model_error_explains_what_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    import faster_whisper

    def missing(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("Cannot find an appropriate cached snapshot folder")

    monkeypatch.setattr(faster_whisper, "WhisperModel", missing)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    transcriber = WhisperTranscriber(
        model_name="large-v3", compute_type="int8", threads=1, language="fr"
    )

    with pytest.raises(ModelLoadError, match="Télécharger le modèle"):
        transcriber.transcribe(np.zeros(16_000, dtype=np.float32))
