import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from fakes import FakePublisher, FakeTranscriber, fake_loader
from scribe_transcriber import archive
from scribe_transcriber.benchmark import check_source, segments_for
from scribe_transcriber.config import Settings
from scribe_transcriber.pipeline import process_session
from scribe_transcriber.storage import (
    ArchiveError,
    archive_session,
    archives_root,
    find_pending_sessions,
    find_session_dir,
    load_session,
)


def keep_audio(directory: Path) -> None:
    """Comme /ecoute-debut conserver:True : le drapeau est dans session.json."""
    path = directory / "session.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["keep_audio"] = True
    path.write_text(json.dumps(data), encoding="utf-8")


def agree_to_keep(directory: Path, users: list[str]) -> None:
    """Joueurs qui ont accepté, dans la demande d'accord, qu'on garde leur audio."""
    path = directory / "session.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["keep_audio_users"] = users
    path.write_text(json.dumps(data), encoding="utf-8")


def test_only_players_who_agreed_have_their_audio_kept(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()  # Gaetan (111) et Lyra (222)
    keep_audio(directory)
    agree_to_keep(directory, ["111"])

    process_session(
        directory,
        settings=settings,
        transcriber=FakeTranscriber(),
        publisher=FakePublisher(),
        audio_loader=fake_loader,
    )

    kept = archives_root(settings.data_dir) / directory.name
    assert {path.name for path in (kept / "audio").iterdir()} == {"111"}
    assert not (directory / "audio").exists()  # l'audio de Lyra est supprimé, pas gardé


def test_nobody_agreed_to_keep_audio_means_deletion(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    keep_audio(directory)
    agree_to_keep(directory, [])

    process_session(
        directory,
        settings=settings,
        transcriber=FakeTranscriber(),
        publisher=FakePublisher(),
        audio_loader=fake_loader,
    )

    assert not (archives_root(settings.data_dir) / directory.name).exists()
    assert not (directory / "audio").exists()


def test_manual_archive_respects_choices(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    agree_to_keep(directory, [])
    with pytest.raises(ArchiveError, match="aucun joueur"):
        archive_session(load_session(directory), settings.data_dir, move_audio=False)


def test_flag_is_optional_for_older_sessions(make_session: Callable[..., Path]) -> None:
    assert load_session(make_session()).keep_audio is False


def test_kept_session_is_moved_to_recordings_after_publication(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    keep_audio(directory)

    process_session(
        directory,
        settings=settings,
        transcriber=FakeTranscriber(),
        publisher=FakePublisher(),
        audio_loader=fake_loader,
    )

    kept = archives_root(settings.data_dir) / directory.name
    assert len(list(kept.glob("audio/*/*.ogg"))) == 3
    assert (kept / "session.json").is_file()
    assert (kept / "transcript.md").is_file()
    assert not (kept / ".published").exists()
    assert not (directory / "audio").exists()  # plus de double exemplaire
    assert (directory / ".published").exists()


def test_failed_archiving_never_deletes_audio(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    keep_audio(directory)
    # Une session du même nom est déjà conservée : la copie est refusée
    (archives_root(settings.data_dir) / directory.name).mkdir(parents=True)

    process_session(
        directory,
        settings=settings,
        transcriber=FakeTranscriber(),
        publisher=FakePublisher(),
        audio_loader=fake_loader,
    )

    assert (directory / "audio").exists()  # rien de perdu


def test_unkept_session_follows_global_setting(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    process_session(
        directory,
        settings=replace(settings, keep_audio=False),
        transcriber=FakeTranscriber(),
        publisher=FakePublisher(),
        audio_loader=fake_loader,
    )
    assert not (directory / "audio").exists()
    assert not archives_root(settings.data_dir).exists()


def test_manual_archive_copies_and_keeps_the_original(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()

    target = archive_session(load_session(directory), settings.data_dir, move_audio=False)

    assert len(list(target.glob("audio/*/*.ogg"))) == 3
    assert len(list(directory.glob("audio/*/*.ogg"))) == 3
    # La copie n'est pas une session à traiter : le passage de nuit l'ignore
    assert find_pending_sessions(settings.data_dir) == [directory]


def test_archiving_twice_or_without_audio_is_refused(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    session = load_session(directory)
    archive_session(session, settings.data_dir, move_audio=False)
    with pytest.raises(ArchiveError, match="déjà conservée"):
        archive_session(session, settings.data_dir, move_audio=False)

    other = make_session("2026-12-19_19-00-00_42")
    for f in other.glob("audio/*/*.ogg"):
        f.unlink()
    with pytest.raises(ArchiveError, match="plus d'audio"):
        archive_session(load_session(other), settings.data_dir, move_audio=False)


def test_benchmark_finds_kept_sessions(
    tmp_path: Path, settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    reference = tmp_path / "texte.txt"
    reference.write_text("Bonjour.", encoding="utf-8")
    assert find_session_dir(settings.data_dir, directory.name) == directory

    # Après publication d'une session conservée, le nom existe aux deux endroits :
    # dans sessions/ sans audio, dans enregistrements/ avec. On prend celle qui a l'audio.
    archive_session(load_session(directory), settings.data_dir, move_audio=True)
    found = find_session_dir(settings.data_dir, directory.name)
    assert found == archives_root(settings.data_dir) / directory.name
    assert check_source(settings, directory.name, None, reference) is None
    assert len(segments_for(settings, directory.name, None)) == 3
    assert find_session_dir(settings.data_dir, "inconnue") is None


def test_archive_command(
    settings: Settings,
    make_session: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SCRIBE_DATA_DIR", str(settings.data_dir))
    directory = make_session()

    assert archive.main([directory.name]) == 0
    assert archive.main(["session-inexistante"]) == 1

    assert archive.main(["--list"]) == 0
    listing = capsys.readouterr().out
    assert directory.name in listing
    assert "Gaetan, Lyra" in listing


def test_empty_or_unknown_name_lists_sessions_with_audio(
    settings: Settings,
    make_session: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("SCRIBE_DATA_DIR", str(settings.data_dir))
    with_audio = make_session("2026-12-18_23-00-00_42")
    without_audio = make_session("2026-12-18_19-00-00_42")
    for f in without_audio.glob("audio/*/*.ogg"):
        f.unlink()

    with caplog.at_level("INFO", logger="scribe_transcriber.archive"):
        assert archive.main([""]) == 1  # $SESSION vide

    messages = "\n".join(r.getMessage() for r in caplog.records)
    assert "Nom de session vide" in messages
    assert with_audio.name in messages
    assert without_audio.name not in messages  # plus d'audio : rien à conserver
