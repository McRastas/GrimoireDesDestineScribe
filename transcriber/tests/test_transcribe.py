import numpy as np
import pytest

from scribe_transcriber.transcribe import (
    BASE_PROMPT,
    ModelLoadError,
    WhisperTranscriber,
    build_initial_prompt,
)


def test_prompt_is_always_punctuated_even_without_glossary() -> None:
    prompt = build_initial_prompt(())
    assert prompt == BASE_PROMPT
    assert any(mark in prompt for mark in ".!?")


def test_prompt_lists_glossary_terms() -> None:
    prompt = build_initial_prompt(("Faerûn", "Luskan"))
    assert prompt.startswith(BASE_PROMPT)
    assert prompt.endswith("Noms utilisés : Faerûn, Luskan.")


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
