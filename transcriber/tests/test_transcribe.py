from scribe_transcriber.transcribe import BASE_PROMPT, build_initial_prompt


def test_prompt_is_always_punctuated_even_without_glossary() -> None:
    prompt = build_initial_prompt(())
    assert prompt == BASE_PROMPT
    assert any(mark in prompt for mark in ".!?")


def test_prompt_lists_glossary_terms() -> None:
    prompt = build_initial_prompt(("Faerûn", "Luskan"))
    assert prompt.startswith(BASE_PROMPT)
    assert prompt.endswith("Noms utilisés : Faerûn, Luskan.")
