from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from fakes import fake_loader
from scribe_transcriber.audio import build_batches
from scribe_transcriber.models import AudioSegment

T0 = datetime(2026, 12, 18, 19, 0, tzinfo=UTC)


def segment(speaker: str, start_s: int) -> AudioSegment:
    return AudioSegment(
        speaker, Path(f"audio/{speaker}/{start_s}.ogg"), T0 + timedelta(seconds=start_s)
    )


def test_one_batch_per_player_in_time_order() -> None:
    segments = [segment("222", 5), segment("111", 10), segment("111", 0)]

    batches = list(build_batches(segments, fake_loader, gap_seconds=1.0))

    assert [b.speaker_id for b in batches] == ["111", "222"]
    gaetan = batches[0]
    # 2 s de parole, 1 s de silence, 2 s de parole, 1 s de silence
    assert [p.offset for p in gaetan.placements] == [0.0, 3.0]
    assert [p.segment.started_at for p in gaetan.placements] == [T0, T0 + timedelta(seconds=10)]
    assert gaetan.duration == pytest.approx(6.0)
    assert gaetan.samples.dtype == np.float32


def test_batches_are_split_at_max_length() -> None:
    segments = [segment("111", s) for s in (0, 10, 20)]

    batches = list(build_batches(segments, fake_loader, max_seconds=5.0, gap_seconds=1.0))

    assert [len(b.placements) for b in batches] == [2, 1]
    assert batches[1].placements[0].offset == 0.0


def test_locate_maps_a_position_to_its_segment() -> None:
    [batch] = build_batches([segment("111", 0), segment("111", 10)], fake_loader)

    first, second = batch.placements
    assert batch.locate(0.0) is first
    assert batch.locate(1.5) is first
    # Dans le silence ajouté entre les deux (de 2 à 3 s) : la plus proche
    assert batch.locate(2.3) is first
    assert batch.locate(2.5) is first  # à égale distance : la précédente
    assert batch.locate(2.7) is second
    assert batch.locate(3.0) is second
    assert batch.locate(4.9) is second
    assert batch.locate(6.0) is second  # après la dernière


def test_unreadable_file_is_skipped() -> None:
    def loader(path: Path) -> np.ndarray:
        if path.stem == "10":
            raise ValueError("fichier corrompu")
        return fake_loader(path)

    [batch] = build_batches([segment("111", s) for s in (0, 10, 20)], loader)

    assert [p.segment.path.stem for p in batch.placements] == ["0", "20"]
