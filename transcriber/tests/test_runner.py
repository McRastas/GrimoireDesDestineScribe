"""Chaque mot revient à son vrai enregistrement ; rien n'est effacé sans être signalé."""

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from fakes import SEGMENT_SECONDS, FakeActivityDetector, FakeTranscriber, fake_loader
from scribe_transcriber.audio import SAMPLE_RATE
from scribe_transcriber.models import TimedText, Word
from scribe_transcriber.storage import list_segments, load_session
from scribe_transcriber.transcription import transcribe_segments

# Dans un lot, les prises de parole sont collées avec 1 s de silence entre elles
GAP = 1.0


class StraddlingTranscriber:
    """Comme Whisper sur un lot : une seule phrase à cheval sur deux enregistrements collés
    l'un après l'autre, alors qu'ils ont eu lieu à une minute d'écart."""

    def transcribe(self, audio: np.ndarray) -> list[TimedText]:
        second = SEGMENT_SECONDS + GAP  # début du second enregistrement dans le lot
        words = (
            Word(0.5, 1.0, " Je"),
            Word(1.0, 1.8, " pousse"),
            Word(second + 0.2, second + 0.6, " la"),
            Word(second + 0.6, second + 1.4, " porte."),
        )
        return [TimedText(0.5, second + 1.4, " Je pousse la porte.", words)]


def test_a_phrase_straddling_two_recordings_is_split_back(
    make_session: Callable[..., Path],
) -> None:
    directory = make_session(segments={"111": [0, 60]})
    first, second = list_segments(load_session(directory))

    pieces = dict(
        transcribe_segments(
            [first, second], StraddlingTranscriber(), audio_loader=fake_loader
        ).pieces
    )

    [before] = pieces[first]
    [after] = pieces[second]
    assert before.text == "Je pousse"
    assert after.text == "la porte."
    # Temps relatifs à chaque enregistrement : « la porte » est bien dit une minute plus tard
    assert (after.start, after.end) == pytest.approx((0.2, 1.4))
    assert [w.text for w in after.words] == [" la", " porte."]


def test_word_times_stay_inside_their_recording(make_session: Callable[..., Path]) -> None:
    class Overflowing:
        def transcribe(self, audio: np.ndarray) -> list[TimedText]:
            # Whisper fait déborder le dernier mot dans le silence ajouté
            words = (Word(1.5, 1.9, " Bon"), Word(1.9, 2.3, "jour."))
            return [TimedText(1.5, 2.3, "Bonjour.", words)]

    [segment] = list_segments(load_session(make_session(segments={"111": [0]})))

    [piece] = dict(transcribe_segments([segment], Overflowing(), audio_loader=fake_loader).pieces)[
        segment
    ]

    assert piece.end == pytest.approx(SEGMENT_SECONDS)


class ElidingTranscriber:
    """« l'aventure » : faster-whisper rend « l » puis « 'aventure ». Ici, Whisper date le
    fragment dans le second enregistrement, collé au premier dans le lot."""

    def transcribe(self, audio: np.ndarray) -> list[TimedText]:
        second = SEGMENT_SECONDS + GAP
        words = (
            Word(1.0, 1.4, " Vers"),
            Word(1.4, 1.9, " l"),
            Word(second, second + 0.4, "'aventure"),
        )
        return [TimedText(1.0, second + 0.4, " Vers l'aventure", words)]


def test_a_fragment_stays_with_its_word_across_recordings(
    make_session: Callable[..., Path],
) -> None:
    first, second = list_segments(load_session(make_session(segments={"111": [0, 60]})))

    pieces = dict(
        transcribe_segments([first, second], ElidingTranscriber(), audio_loader=fake_loader).pieces
    )

    [piece] = pieces[first]
    assert piece.text == "Vers l'aventure"  # jamais « Vers l » d'un côté, « 'aventure » de l'autre
    assert second not in pieces
    assert piece.words[-1].outside  # daté par Whisper hors de cet enregistrement


class EarlyTranscriber:
    """Whisper fait commencer le premier mot du second enregistrement dans le silence
    ajouté entre les deux, plus près du second que du premier."""

    def transcribe(self, audio: np.ndarray) -> list[TimedText]:
        second = SEGMENT_SECONDS + GAP
        words = (
            Word(second - 0.4, second - 0.1, " Alors"),
            Word(second + 0.1, second + 0.5, " on"),
            Word(second + 0.5, second + 0.9, " y"),
            Word(second + 0.9, second + 1.3, " va."),
        )
        return [TimedText(second - 0.4, second + 1.3, " Alors on y va.", words)]


def test_a_word_in_the_added_silence_goes_to_the_nearest_recording(
    make_session: Callable[..., Path],
) -> None:
    first, second = list_segments(load_session(make_session(segments={"111": [0, 60]})))

    transcription = transcribe_segments(
        [first, second], EarlyTranscriber(), audio_loader=fake_loader
    )

    pieces = dict(transcription.pieces)
    assert first not in pieces  # avant : « Alors » restait seul, collé à la fin du premier
    [piece] = pieces[second]
    assert piece.text == "Alors on y va."
    alors, *others = piece.words
    assert (alors.start, alors.end) == (0.0, 0.0)  # ramené au début de l'enregistrement
    assert alors.outside  # heure incertaine, signalée dans la chronique
    assert not any(word.outside for word in others)
    # La transcription brute garde l'heure que Whisper avait donnée
    [raw] = transcription.raw[second]
    assert (raw.words[0].start, raw.words[0].end) == pytest.approx((-0.4, -0.1))


def test_glued_words_are_separated_and_counted(make_session: Callable[..., Path]) -> None:
    class Gluing:
        def transcribe(self, audio: np.ndarray) -> list[TimedText]:
            texts = [" Je", " vais", " dansDans", " la", " forêt."]
            words = tuple(Word(i * 0.3, (i + 1) * 0.3, t) for i, t in enumerate(texts))
            return [TimedText(0.0, 1.5, " Je vais dansDans la forêt.", words)]

    [segment] = list_segments(load_session(make_session(segments={"111": [0]})))

    transcription = transcribe_segments([segment], Gluing(), audio_loader=fake_loader)

    [piece] = dict(transcription.pieces)[segment]
    assert piece.text == "Je vais dans Dans la forêt."
    assert piece.words[2].text == " dans Dans"  # mêmes heures, espace rétabli
    assert transcription.glued_words == 1
    [raw] = transcription.raw[segment]
    assert raw.text == "Je vais dansDans la forêt."  # la transcription brute reste intacte


class InventingTranscriber:
    def __init__(self, text: str) -> None:
        self.text = text

    def transcribe(self, audio: np.ndarray) -> list[TimedText]:
        tokens = self.text.split()
        words = tuple(Word(i * 0.1, (i + 1) * 0.1, f" {t}") for i, t in enumerate(tokens))
        return [TimedText(0.0, len(tokens) * 0.1, self.text, words)]


def test_an_invented_phrase_is_flagged_not_dropped(make_session: Callable[..., Path]) -> None:
    [segment] = list_segments(load_session(make_session(segments={"111": [0]})))
    text = "Sous-titres réalisés par la communauté d'Amara.org"

    result = transcribe_segments([segment], InventingTranscriber(text), audio_loader=fake_loader)

    [piece] = dict(result.pieces)[segment]
    assert piece.invented
    assert piece.text == text
    assert result.invented == 1


def test_a_loop_is_reduced_with_a_note_and_kept_in_raw(make_session: Callable[..., Path]) -> None:
    [segment] = list_segments(load_session(make_session(segments={"111": [0]})))

    result = transcribe_segments(
        [segment], InventingTranscriber("je sais pas. " * 6), audio_loader=fake_loader
    )

    [piece] = dict(result.pieces)[segment]
    assert piece.text == "je sais pas."
    assert piece.notes == ("Boucle de Whisper réduite : « je sais pas. » répété 6 fois",)
    assert result.repeated_words == 15
    # La transcription brute garde tout, sans traitement
    [raw] = result.raw[segment]
    assert raw.text.count("je sais pas.") == 6


def test_speech_is_detected_for_each_recording(make_session: Callable[..., Path]) -> None:
    segments = list_segments(load_session(make_session(segments={"111": [0, 10], "222": [5]})))
    detector = FakeActivityDetector()

    result = transcribe_segments(
        segments, FakeTranscriber(), audio_loader=fake_loader, activity_detector=detector
    )

    assert detector.calls == 2  # un appel par lot
    assert result.speech is not None
    assert {segment: regions for segment, regions in result.speech.items()} == {
        segment: [(0.0, float(SEGMENT_SECONDS))] for segment in segments
    }


def test_without_detector_speech_is_unknown(make_session: Callable[..., Path]) -> None:
    segments = list_segments(load_session(make_session()))
    assert transcribe_segments(segments, FakeTranscriber(), audio_loader=fake_loader).speech is None


def test_unreadable_recordings_are_listed(make_session: Callable[..., Path]) -> None:
    segments = list_segments(load_session(make_session(segments={"111": [0, 10]})))
    broken = segments[1]

    def loader(path: Path) -> np.ndarray:
        if path == broken.path:
            raise OSError("fichier abîmé")
        return fake_loader(path)

    result = transcribe_segments(segments, FakeTranscriber(), audio_loader=loader)

    assert result.unreadable == [broken]
    assert len(result.pieces) == 1


def test_samples_reach_the_detector_unchanged(make_session: Callable[..., Path]) -> None:
    seen: list[int] = []

    class Spy(FakeActivityDetector):
        def detect(self, samples: np.ndarray) -> list[tuple[float, float]]:
            seen.append(len(samples))
            return super().detect(samples)

    [segment] = list_segments(load_session(make_session(segments={"111": [0]})))
    transcribe_segments(
        [segment], FakeTranscriber(), audio_loader=fake_loader, activity_detector=Spy()
    )
    assert seen == [int((SEGMENT_SECONDS + GAP) * SAMPLE_RATE)]
