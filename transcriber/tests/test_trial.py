"""Essai sur une session enregistrée : la chronique est écrite à part, rien n'est publié."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from fakes import FakeTranscriber, fake_loader
from scribe_transcriber.commands import trial
from scribe_transcriber.config import Settings
from scribe_transcriber.storage import CONSENT_FILE, archives_root


def archive(directory: Path, settings: Settings) -> Path:
    """Range la session dans enregistrements/, comme scribe-archive."""
    target = archives_root(settings.data_dir) / directory.name
    target.parent.mkdir(parents=True, exist_ok=True)
    directory.rename(target)
    return target


def test_trial_writes_the_chronicle_apart(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()

    output = trial.run_trial(directory, settings, FakeTranscriber(), fake_loader)

    assert output == settings.data_dir / "essais" / f"{directory.name}_tiny.md"
    # La transcription brute à côté, nommée dans l'en-tête
    raw = output.with_name(f"{directory.name}_tiny.brut.json")
    assert json.loads(raw.read_text(encoding="utf-8"))["session_id"] == directory.name
    assert f"- Transcription brute : {raw.name}" in output.read_text(encoding="utf-8")
    content = output.read_text(encoding="utf-8")
    assert "] Gaetan**" in content
    assert "] Lyra**" in content
    # La session elle-même ne bouge pas : ni chronique, ni publication, audio intact
    assert not (directory / "transcript.md").exists()
    assert not (directory / ".published").exists()
    assert any(directory.glob("audio/*/*.ogg"))


def test_trial_on_a_kept_recording(settings: Settings, make_session: Callable[..., Path]) -> None:
    kept = archive(make_session(), settings)

    output = trial.run_trial(kept, settings, FakeTranscriber(), fake_loader)

    assert output is not None
    assert "] Gaetan**" in output.read_text(encoding="utf-8")


def test_a_player_who_refused_is_never_transcribed(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    kept = archive(make_session(), settings)
    (settings.data_dir / CONSENT_FILE).write_text(
        json.dumps({"schema_version": 1, "users": {"222": {"record": False, "keep_audio": False}}}),
        encoding="utf-8",
    )

    output = trial.run_trial(kept, settings, FakeTranscriber(), fake_loader)

    assert output is not None
    assert "Lyra" not in output.read_text(encoding="utf-8")


def test_one_file_per_model() -> None:
    data_dir = Path("/data")
    assert trial.trial_path(data_dir, "s", "large-v3-turbo").name == "s_large-v3-turbo.md"
    # Un modèle converti : le nom du dossier, pas « ctranslate2 »
    assert trial.trial_path(data_dir, "s", "/models/fr-dec4/ctranslate2").name == "s_fr-dec4.md"


def test_list_shows_waiting_and_kept_sessions_with_audio(
    settings: Settings,
    make_session: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SCRIBE_DATA_DIR", str(settings.data_dir))
    waiting = make_session("2026-12-20_19-00-00_42")
    kept = archive(make_session("2026-12-19_19-00-00_42"), settings)
    without_audio = make_session("2026-12-18_19-00-00_42")
    for audio in without_audio.glob("audio/*/*.ogg"):
        audio.unlink()

    assert trial.main(["--list"]) == 0

    out = capsys.readouterr().out
    assert f"{waiting.name}  (en attente)" in out
    assert f"{kept.name}  (conservée)" in out
    assert "Gaetan, Lyra" in out
    assert without_audio.name not in out  # plus d'audio : rien à retranscrire


@pytest.mark.parametrize("argv", [[], [""], ["session-inexistante"]])
def test_missing_or_unknown_session_lists_the_choices(
    argv: list[str],
    settings: Settings,
    make_session: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SCRIBE_DATA_DIR", str(settings.data_dir))
    directory = make_session()

    assert trial.main(argv) == 2
    assert directory.name in capsys.readouterr().out
