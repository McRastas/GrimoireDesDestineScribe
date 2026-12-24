"""Le dernier choix des joueurs l'emporte : un joueur qui se rétracte après la partie
n'apparaît pas dans la chronique, et son audio conservé est supprimé."""

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from fakes import FakePublisher, FakeTranscriber, fake_loader
from scribe_transcriber.config import Settings
from scribe_transcriber.models import TimedText
from scribe_transcriber.pipeline import process_pending, process_session
from scribe_transcriber.storage import (
    CONSENT_FILE,
    ConsentFormatError,
    Consents,
    apply_latest_choices,
    archives_root,
    load_consents,
    load_session,
    purge_refused_audio,
)


def write_consents(data_dir: Path, users: dict[str, dict[str, object]]) -> None:
    """Comme l'enregistreur : un choix par joueur dans accords.json."""
    content = {"schema_version": 1, "users": users}
    (data_dir / CONSENT_FILE).write_text(json.dumps(content), encoding="utf-8")


def edit_session(directory: Path, **fields: object) -> None:
    path = directory / "session.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(fields)
    path.write_text(json.dumps(data), encoding="utf-8")


ACCEPTS = {"record": True, "keep_audio": False}
ACCEPTS_AND_KEEPS = {"record": True, "keep_audio": True}
REFUSES = {"record": False, "keep_audio": False}


# --- Lecture de accords.json -----------------------------------------------------------


def test_without_consent_file_nothing_changes(tmp_path: Path) -> None:
    assert load_consents(tmp_path) == Consents()


def test_consents_are_read(tmp_path: Path) -> None:
    write_consents(tmp_path, {"111": ACCEPTS_AND_KEEPS, "222": ACCEPTS, "333": REFUSES})
    consents = load_consents(tmp_path)
    assert consents.refused == {"333"}
    assert consents.no_keep == {"222", "333"}


def test_only_a_real_boolean_counts_as_agreement(tmp_path: Path) -> None:
    write_consents(tmp_path, {"111": {"record": "oui", "keep_audio": 1}})
    consents = load_consents(tmp_path)
    assert consents.refused == {"111"}
    assert consents.no_keep == {"111"}


@pytest.mark.parametrize(
    "content",
    ["{ pas du json", json.dumps({"schema_version": 2, "users": {}}), json.dumps([1, 2])],
)
def test_unreadable_consent_file_is_an_error(tmp_path: Path, content: str) -> None:
    (tmp_path / CONSENT_FILE).write_text(content, encoding="utf-8")
    with pytest.raises(ConsentFormatError):
        load_consents(tmp_path)


def test_each_choice_must_be_an_object(tmp_path: Path) -> None:
    (tmp_path / CONSENT_FILE).write_text(
        json.dumps({"schema_version": 1, "users": {"111": True}}), encoding="utf-8"
    )
    with pytest.raises(ConsentFormatError, match="users"):
        load_consents(tmp_path)


# --- Session en attente ----------------------------------------------------------------


def test_player_who_withdrew_is_removed_from_waiting_session(
    make_session: Callable[..., Path],
) -> None:
    directory = make_session()  # Gaetan (111) et Lyra (222)
    edit_session(directory, not_recorded=1, keep_audio_users=["111", "222"])
    (directory / "transcript.md").write_text("Euh, je lance un sort. (Lyra)", encoding="utf-8")
    (directory / "transcription-brute.json").write_text("{}", encoding="utf-8")
    (directory / "recit.md").write_text("Lyra lança un sort.", encoding="utf-8")
    (directory / "publication.json").write_text('{"sent": 1}', encoding="utf-8")

    session = apply_latest_choices(load_session(directory), Consents(refused=frozenset({"222"})))

    assert session.participants == {"111": "Gaetan"}
    assert session.not_recorded == 2
    assert session.keep_audio_users == {"111"}
    assert not (directory / "audio" / "222").exists()
    assert (directory / "audio" / "111").exists()
    # Tout ce qui contenait sa voix est refait sans lui, publication comprise
    for derived in ("transcript.md", "transcription-brute.json", "recit.md", "publication.json"):
        assert not (directory / derived).exists()
    # Écrit dans session.json : le retrait tient au prochain passage
    assert load_session(directory) == session


def test_player_who_no_longer_wants_audio_kept(make_session: Callable[..., Path]) -> None:
    directory = make_session()
    edit_session(directory, keep_audio_users=["111", "222"])
    (directory / "transcript.md").write_text("chronique", encoding="utf-8")

    session = apply_latest_choices(load_session(directory), Consents(no_keep=frozenset({"222"})))

    assert session.keep_audio_users == {"111"}
    assert session.participants == {"111": "Gaetan", "222": "Lyra"}  # toujours retranscrit
    assert (directory / "transcript.md").exists()


def test_nothing_changes_returns_the_same_session(make_session: Callable[..., Path]) -> None:
    directory = make_session()
    before = (directory / "session.json").read_text(encoding="utf-8")
    session = load_session(directory)

    # 333 a refusé, mais il n'était pas dans cette partie
    after = apply_latest_choices(session, Consents(refused=frozenset({"333"})))

    assert after is session
    assert (directory / "session.json").read_text(encoding="utf-8") == before


def test_unknown_fields_of_session_file_are_kept(make_session: Callable[..., Path]) -> None:
    directory = make_session()
    edit_session(directory, champ_futur="à garder")

    apply_latest_choices(load_session(directory), Consents(refused=frozenset({"222"})))

    data = json.loads((directory / "session.json").read_text(encoding="utf-8"))
    assert data["champ_futur"] == "à garder"


def test_withdrawn_player_is_absent_from_the_chronicle(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    write_consents(settings.data_dir, {"111": ACCEPTS, "222": REFUSES})
    publisher = FakePublisher()

    process_session(
        directory,
        settings=settings,
        transcriber=FakeTranscriber(),
        publisher=publisher,
        audio_loader=fake_loader,
    )

    [message] = publisher.published
    assert "] Gaetan**" in message["content"]
    assert "Lyra" not in message["content"]
    assert "- Non enregistrés : 1 participant" in message["content"]


def test_player_who_withdraws_during_transcription_is_removed_before_publishing(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()

    class WithdrawsMidway(FakeTranscriber):
        """Lyra se rétracte pendant que la nuit tourne, après le premier lot."""

        def transcribe(self, audio: np.ndarray) -> list[TimedText]:
            if self.calls == 0:
                write_consents(settings.data_dir, {"111": ACCEPTS, "222": REFUSES})
            return super().transcribe(audio)

    publisher = FakePublisher()
    process_session(
        directory,
        settings=settings,
        transcriber=WithdrawsMidway(),
        publisher=publisher,
        audio_loader=fake_loader,
    )

    [message] = publisher.published
    assert "Lyra" not in message["content"]
    assert "] Gaetan**" in message["content"]


def test_session_where_everybody_withdrew_is_not_published(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    directory = make_session()
    write_consents(settings.data_dir, {"111": REFUSES, "222": REFUSES})
    publisher = FakePublisher()

    result = process_session(
        directory,
        settings=settings,
        transcriber=FakeTranscriber(),
        publisher=publisher,
        audio_loader=fake_loader,
    )

    assert not result.published
    assert publisher.published == []
    assert not (directory / "audio").exists() or not any((directory / "audio").iterdir())
    assert (directory / ".published").exists()  # traitée : elle ne reste pas en attente


# --- Audio déjà conservé ---------------------------------------------------------------


def test_kept_audio_of_a_player_who_refuses_is_deleted(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    archived = make_session()
    target = archives_root(settings.data_dir) / archived.name
    target.parent.mkdir(parents=True)
    archived.rename(target)
    published = make_session("2026-12-19_19-00-00_42")
    (published / ".published").write_text("", encoding="utf-8")
    waiting = make_session("2026-12-20_19-00-00_42")

    removed = purge_refused_audio(settings.data_dir, Consents(refused=frozenset({"222"})))

    assert sorted(removed) == sorted([target / "audio" / "222", published / "audio" / "222"])
    assert (target / "audio" / "111").exists()
    # Une session en attente est traitée à part, au moment de la transcrire
    assert (waiting / "audio" / "222").exists()


def test_not_wanting_audio_kept_does_not_touch_existing_recordings(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    archived = make_session()
    target = archives_root(settings.data_dir) / archived.name
    target.parent.mkdir(parents=True)
    archived.rename(target)

    assert purge_refused_audio(settings.data_dir, Consents(no_keep=frozenset({"222"}))) == []
    assert (target / "audio" / "222").exists()


def test_nightly_run_deletes_refused_audio_first(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    archived = make_session()
    target = archives_root(settings.data_dir) / archived.name
    target.parent.mkdir(parents=True)
    archived.rename(target)
    write_consents(settings.data_dir, {"222": REFUSES})

    failures = process_pending(
        settings, transcriber=FakeTranscriber(), publisher=FakePublisher(), audio_loader=fake_loader
    )

    assert failures == 0
    assert not (target / "audio" / "222").exists()


def test_refusing_recording_also_refuses_keeping_audio() -> None:
    assert Consents(refused=frozenset({"222"})).no_keep == {"222"}


def raw_with(*speakers: str) -> str:
    """Transcription brute minimale où parlent ces joueurs."""
    return json.dumps({"segments": [{"speaker_id": speaker} for speaker in speakers]})


def test_raw_transcripts_and_trials_with_a_refusing_player_are_deleted(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    archived = make_session()
    target = archives_root(settings.data_dir) / archived.name
    target.parent.mkdir(parents=True)
    archived.rename(target)
    (target / "transcription-brute.json").write_text(raw_with("111", "222"), encoding="utf-8")
    trials = settings.data_dir / "essais"
    trials.mkdir()
    for name, speakers in (("avec-lyra", ("111", "222")), ("sans-lyra", ("111",))):
        (trials / f"{name}.brut.json").write_text(raw_with(*speakers), encoding="utf-8")
        (trials / f"{name}.md").write_text("chronique d'essai", encoding="utf-8")

    purge_refused_audio(settings.data_dir, Consents(refused=frozenset({"222"})))

    assert not (target / "transcription-brute.json").exists()
    assert not (trials / "avec-lyra.brut.json").exists()
    assert not (trials / "avec-lyra.md").exists()
    assert (trials / "sans-lyra.brut.json").exists()  # Lyra n'y parle pas
    assert (trials / "sans-lyra.md").exists()


def test_private_transcripts_and_stories_of_a_refusing_player_are_deleted(
    settings: Settings, make_session: Callable[..., Path]
) -> None:
    # Avec le récit, la transcription n'est plus publiée : elle disparaît avec la voix
    published = make_session()
    (published / ".published").write_text("2026-12-19", encoding="utf-8")
    (published / "transcription-brute.json").write_text(raw_with("111", "222"), encoding="utf-8")
    (published / "transcript.md").write_text("transcription", encoding="utf-8")
    (published / "recit.md").write_text("récit", encoding="utf-8")
    trials = settings.data_dir / "essais"
    trials.mkdir()
    relecture = trials / f"{published.name}_large-v3-turbo.recit-qwen3-8b.md"
    relecture.write_text("récit d'essai", encoding="utf-8")
    (trials / "essai.brut.json").write_text(raw_with("222"), encoding="utf-8")
    (trials / "essai.md").write_text("chronique d'essai", encoding="utf-8")
    (trials / "essai.recit-ministral-8b.md").write_text("récit d'essai", encoding="utf-8")

    purge_refused_audio(settings.data_dir, Consents(refused=frozenset({"222"})))

    for name in ("transcription-brute.json", "transcript.md", "recit.md"):
        assert not (published / name).exists()
    assert not relecture.exists()
    assert not any(trials.iterdir())
