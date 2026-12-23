"""Chevauchements calculés sur la voix réelle, silences exclus."""

from datetime import UTC, datetime, timedelta

import pytest

from scribe_transcriber.chronicle import Overlap, find_overlaps
from scribe_transcriber.models import SpokenWord, Utterance

T0 = datetime(2026, 12, 18, 19, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def intervention(
    speaker: str, words: list[tuple[float, float]], *, exact: bool = True
) -> Utterance:
    spoken = tuple(SpokenWord(at(s), at(e), " mot", exact=exact) for s, e in words)
    return Utterance(speaker, speaker, spoken[0].start, spoken[-1].end, "…", words=spoken)


def voice(*spans: tuple[float, float]) -> list[tuple[datetime, datetime]]:
    return [(at(s), at(e)) for s, e in spans]


# Ohko parle de 0 à 10 s, avec un silence de 3 à 6 s au milieu de son intervention
OHKO = intervention("Ohko", [(0, 3), (6, 10)])


def test_speech_during_a_silence_is_not_an_overlap() -> None:
    reply = intervention("McRastas", [(3.5, 5.5)])
    speech = {"Ohko": voice((0, 3), (6, 10)), "McRastas": voice((3.5, 5.5))}

    # Les bornes se recouvrent (0-10 et 3,5-5,5), mais personne ne parlait en même temps
    assert find_overlaps([OHKO, reply], speech) == [None, None]


def test_real_overlap_is_measured_on_the_voice() -> None:
    cut = intervention("McRastas", [(9.2, 11.0)])
    speech = {"Ohko": voice((0, 3), (6, 10)), "McRastas": voice((9.2, 11.0))}

    _, overlap = find_overlaps([OHKO, cut], speech)

    assert overlap == Overlap(("Ohko",), timedelta(seconds=0.8), certain=True)


def test_an_insignificant_overlap_is_ignored() -> None:
    cut = intervention("McRastas", [(9.8, 11.0)])
    speech = {"Ohko": voice((0, 3), (6, 10)), "McRastas": voice((9.8, 11.0))}
    assert find_overlaps([OHKO, cut], speech) == [None, None]  # 0,2 s < 0,3 s


def test_without_detection_the_words_are_used() -> None:
    cut = intervention("McRastas", [(2.0, 2.5), (2.5, 4.0)])

    _, overlap = find_overlaps([OHKO, cut])

    # Mots d'Ohko jusqu'à 3 s : 1 s commune ; ses 3 s de silence ne comptent pas
    assert overlap == Overlap(("Ohko",), timedelta(seconds=1), certain=True)


def test_bounds_only_give_a_potential_overlap() -> None:
    whole = intervention("Ohko", [(0, 10)], exact=False)  # phrase sans le détail des mots
    cut = intervention("McRastas", [(4.0, 5.0)])

    _, overlap = find_overlaps([whole, cut])

    assert overlap is not None
    assert not overlap.certain
    assert overlap.duration == timedelta(seconds=1)


def test_everybody_still_talking_is_named() -> None:
    lift = intervention("Lift", [(1.0, 9.5)])
    bill = intervention("Bill", [(7.0, 8.0)])

    overlaps = find_overlaps([OHKO, lift, bill])

    assert overlaps[1] == Overlap(("Ohko",), timedelta(seconds=5.5), certain=True)
    assert overlaps[2] == Overlap(("Ohko", "Lift"), timedelta(seconds=1), certain=True)


def test_invented_phrases_never_overlap() -> None:
    invented = Utterance("Lift", "Lift", at(1), at(2), "Amara.org", invented=True)
    assert find_overlaps([OHKO, invented]) == [None, None]


@pytest.mark.parametrize("gap", [0.0, 5.0])
def test_one_player_never_overlaps_himself(gap: float) -> None:
    again = intervention("Ohko", [(9.0 + gap, 12.0 + gap)])
    assert find_overlaps([OHKO, again]) == [None, None]
