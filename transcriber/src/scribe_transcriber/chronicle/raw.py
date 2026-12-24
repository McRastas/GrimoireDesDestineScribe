"""Transcription brute : tout ce que Whisper a produit, sans aucun traitement.

Gardée à côté de la chronique (``transcription-brute.json``), elle sert :
- à vérifier ce que la chronique a signalé ou réduit (phrases inventées, boucles) ;
- à un second traitement, qui y trouve chaque mot avec son heure et la confiance de
  Whisper, et la voix détectée sur chaque piste ;
- à rien d'autre : elle n'est jamais publiée.

Les heures sont écrites au format ISO 8601, à la milliseconde, dans le fuseau de la
chronique (par exemple « 2026-12-21T18:11:02.340+01:00 »). Ce sont celles de Whisper :
un mot qu'il plaçait dans le silence ajouté entre deux enregistrements garde cette heure,
même hors de son enregistrement (la chronique l'y ramène, et signale l'heure incertaine).
"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from ..models import AudioSegment, SessionInfo, TimedText

RAW_FORMAT = "scribe-transcription-brute"
RAW_VERSION = 1


def raw_transcript(
    session: SessionInfo,
    segments: Sequence[AudioSegment],
    raw: dict[AudioSegment, list[TimedText]],
    speech: dict[AudioSegment, list[tuple[float, float]]] | None,
    unreadable: Sequence[AudioSegment],
    tz: ZoneInfo,
    *,
    model: str,
    language: str,
    durations: Mapping[AudioSegment, float] | None = None,
) -> dict[str, Any]:
    """Contenu du fichier, prêt à être écrit en JSON. ``durations`` : durée de chaque
    prise de parole, en secondes (facultative : absente des fichiers plus anciens)."""

    def at(segment: AudioSegment, seconds: float) -> str:
        moment: datetime = segment.started_at + timedelta(seconds=seconds)
        return moment.astimezone(tz).isoformat(timespec="milliseconds")

    lost = set(unreadable)
    entries = []
    for segment in sorted(segments, key=lambda s: (s.started_at, s.speaker_id)):
        try:
            file = segment.path.relative_to(session.directory).as_posix()
        except ValueError:
            file = segment.path.name
        regions = None if speech is None else speech.get(segment)
        entries.append(
            {
                "speaker_id": segment.speaker_id,
                "speaker": session.speaker_name(segment.speaker_id),
                "file": file,
                "start": at(segment, 0),
                "duration": None
                if durations is None or segment not in durations
                else round(durations[segment], 3),
                "readable": segment not in lost,
                # null : voix non détectée (détection désactivée ou en échec)
                "speech": None
                if regions is None
                else [[at(segment, start), at(segment, end)] for start, end in regions],
                "pieces": [
                    {
                        "start": at(segment, piece.start),
                        "end": at(segment, piece.end),
                        "text": piece.text,
                        "words": [
                            {
                                "start": at(segment, word.start),
                                "end": at(segment, word.end),
                                "text": word.text,
                                "probability": round(word.probability, 3),
                            }
                            for word in piece.words
                        ],
                    }
                    for piece in raw.get(segment, [])
                ],
            }
        )
    return {
        "format": RAW_FORMAT,
        "version": RAW_VERSION,
        "session_id": session.session_id,
        "channel": session.channel_name,
        "timezone": str(tz),
        "model": model,
        "language": language,
        "segments": entries,
    }


def speakers_in(raw_content: dict[str, Any]) -> set[str]:
    """Joueurs présents dans une transcription brute (pour appliquer leurs refus)."""
    return {entry.get("speaker_id", "") for entry in raw_content.get("segments", [])}
