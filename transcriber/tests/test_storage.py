import json
from collections.abc import Callable
from pathlib import Path

import pytest

from scribe_transcriber.storage import (
    SessionFormatError,
    find_pending_sessions,
    list_segments,
    load_session,
    mark_published,
)


def test_find_pending_ignores_unfinished_and_published(
    tmp_path: Path, make_session: Callable[..., Path]
) -> None:
    done = make_session("2026-12-18_19-00-00_42")
    published = make_session("2026-12-11_19-00-00_42")
    mark_published(load_session(published))
    in_progress = tmp_path / "sessions" / "2026-12-19_19-00-00_42"
    (in_progress / "audio").mkdir(parents=True)  # pas encore de session.json

    assert find_pending_sessions(tmp_path) == [done]


def test_find_pending_without_sessions_dir(tmp_path: Path) -> None:
    assert find_pending_sessions(tmp_path) == []


def test_load_session(make_session: Callable[..., Path]) -> None:
    session = load_session(make_session())
    assert session.channel_name == "Taverne"
    assert session.speaker_name("222") == "Lyra"
    assert session.duration.total_seconds() == 3 * 3600 + 12 * 60


def test_load_session_rejects_unknown_schema(make_session: Callable[..., Path]) -> None:
    directory = make_session()
    path = directory / "session.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["schema_version"] = 99
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(SessionFormatError, match="version"):
        load_session(directory)


def edit_session(directory: Path, **fields: object) -> None:
    path = directory / "session.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(fields)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_consent_fields_are_optional(make_session: Callable[..., Path]) -> None:
    session = load_session(make_session())
    assert session.not_recorded == 0
    assert session.keep_audio_users is None  # session d'avant la demande d'accord


def test_consent_fields_are_read(make_session: Callable[..., Path]) -> None:
    directory = make_session()
    edit_session(directory, not_recorded=2, keep_audio_users=["111"])
    session = load_session(directory)
    assert session.not_recorded == 2
    assert session.keep_audio_users == frozenset({"111"})


@pytest.mark.parametrize(
    "fields",
    [
        {"not_recorded": -1},
        {"not_recorded": "deux"},
        {"not_recorded": True},
        {"keep_audio_users": "111"},
        {"keep_audio_users": [111]},
    ],
)
def test_invalid_consent_fields_are_rejected(
    make_session: Callable[..., Path], fields: dict[str, object]
) -> None:
    directory = make_session()
    edit_session(directory, **fields)
    with pytest.raises(SessionFormatError):
        load_session(directory)


def test_list_segments_sorted_by_start(make_session: Callable[..., Path]) -> None:
    directory = make_session(segments={"111": [0, 10], "222": [5]})
    (directory / "audio" / "111" / "notes.ogg").write_bytes(b"")  # nom inattendu : ignoré

    segments = list_segments(load_session(directory))

    assert [s.speaker_id for s in segments] == ["111", "222", "111"]
    assert (segments[1].started_at - segments[0].started_at).total_seconds() == 5
