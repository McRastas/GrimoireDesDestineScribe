"""Contrôle automatique de la chronique, avant publication.

Vérifie que le découpage et la mise en ordre n'ont rien perdu ni rien inventé :

- aucune prise de parole perdue : chacune a du texte, de la voix signalée comme non
  transcrite, ou aucune voix détectée ; les fichiers illisibles sont signalés ;
- aucun mot perdu ni dupliqué : chaque mot reconnu se retrouve une fois, et une seule,
  dans une intervention du même joueur (c'est aussi le contrôle d'attribution) ;
- chaque intervention appartient à un participant connu de la session ;
- horodatages cohérents : début avant fin, mots dans l'ordre et dans leur intervention,
  dans les horaires de la session, interventions triées ; les heures douteuses (durée
  nulle, par exemple) sont comptées, et signalées à leur place (voir timing.py) ;
- chevauchements cohérents : au moins 300 ms, jamais plus que l'intervention, jamais
  avec soi-même ;
- aucune réplique en double : même joueur, même texte, à moins d'une seconde d'écart.

Les alertes n'empêchent pas la publication : elles sont écrites dans la chronique et dans
le journal, pour qu'on sache quoi vérifier.
"""

import itertools
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..models import AudioSegment, SessionInfo, TimedText, Utterance
from .overlaps import MIN_OVERLAP, Overlap
from .timing import timing_doubts

# Marge sur les horaires de la session : l'enregistreur note la fin après les derniers paquets
_SESSION_MARGIN = timedelta(seconds=5)
# Deux répliques identiques d'un même joueur à moins d'une seconde : un doublon
_DUPLICATE_WINDOW = timedelta(seconds=1)
# Au-delà, les alertes du même genre sont résumées par leur nombre
_MAX_DETAILS = 10
_SPACES = re.compile(r"\s+")


@dataclass(slots=True)
class QualityReport:
    """Résultat du contrôle : des constats chiffrés, et des alertes s'il y a lieu."""

    facts: list[str] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.alerts

    def summary(self) -> str:
        """Une ligne pour l'en-tête de la chronique."""
        if self.ok:
            return "aucun problème détecté"
        count = len(self.alerts)
        plural = "s" if count > 1 else ""
        return f"{count} alerte{plural}, détaillée{plural} en fin de chronique"


def check_quality(
    session: SessionInfo,
    segments: Sequence[AudioSegment],
    transcribed: Sequence[tuple[AudioSegment, Sequence[TimedText]]],
    speech: dict[AudioSegment, list[tuple[float, float]]] | None,
    unreadable: Sequence[AudioSegment],
    utterances: Sequence[Utterance],
    interventions: Sequence[Utterance],
    overlaps: Sequence[Overlap | None],
    tz: ZoneInfo,
    *,
    invented: int = 0,
    repeated_words: int = 0,
    glued_words: int = 0,
) -> QualityReport:
    """``utterances`` : les phrases avant découpage ; ``interventions`` : après.
    ``tz`` : fuseau des heures citées dans les alertes, le même que la chronique.
    ``invented``, ``repeated_words``, ``glued_words`` : comptes de la transcription."""
    report = QualityReport()

    def clock(moment: datetime) -> str:
        return f"{moment.astimezone(tz):%H:%M:%S}"

    _check_segments(report, segments, transcribed, speech, unreadable, clock)
    _check_words(report, utterances, interventions)
    _check_speakers(report, session, interventions)
    _check_times(report, session, interventions, clock)
    _check_overlaps(report, interventions, overlaps, clock)
    _check_duplicates(report, interventions, clock)
    if invented:
        report.facts.append(
            f"Phrases signalées comme inventées par Whisper : {invented} (visibles à leur place)"
        )
    if repeated_words:
        report.facts.append(
            f"Mots retirés de boucles de Whisper : {repeated_words} (une note le signale)"
        )
    if glued_words:
        report.facts.append(
            f"Espaces rétablis entre deux mots collés par Whisper (« dansDans ») : {glued_words}"
        )
    return report


def _detail(report: QualityReport, title: str, items: Sequence[str]) -> None:
    """Une alerte, avec ses premiers cas en exemple."""
    if not items:
        return
    shown = "; ".join(items[:_MAX_DETAILS])
    more = f" (et {len(items) - _MAX_DETAILS} autres)" if len(items) > _MAX_DETAILS else ""
    report.alerts.append(f"{title} : {shown}{more}")


# Heure lisible d'un instant, dans le fuseau de la chronique
_Clock = Callable[[datetime], str]


def _check_segments(
    report: QualityReport,
    segments: Sequence[AudioSegment],
    transcribed: Sequence[tuple[AudioSegment, Sequence[TimedText]]],
    speech: dict[AudioSegment, list[tuple[float, float]]] | None,
    unreadable: Sequence[AudioSegment],
    clock: _Clock,
) -> None:
    with_text = {segment for segment, pieces in transcribed if any(not p.invented for p in pieces)}
    lost = set(unreadable)
    silent = voiced_without_text = 0
    if speech is not None:
        for segment in segments:
            if segment in with_text or segment in lost:
                continue
            if speech.get(segment):
                voiced_without_text += 1
            else:
                silent += 1
    parts = [f"{len(segments)} enregistrées", f"{len(with_text)} avec du texte"]
    if speech is not None:
        parts += [
            f"{voiced_without_text} avec de la voix non transcrite (signalée à sa place)",
            f"{silent} sans voix détectée (bruit, souffle)",
        ]
    else:
        parts.append("détection de voix non faite")
    if lost:
        parts.append(f"{len(lost)} illisibles")
    report.facts.append("Prises de parole : " + ", ".join(parts))
    _detail(
        report,
        "Prises de parole illisibles, leur contenu manque",
        [
            f"{segment.speaker_id} à {clock(segment.started_at)}"
            for segment in sorted(lost, key=lambda segment: segment.started_at)
        ],
    )


def _word_keys(utterances: Sequence[Utterance]) -> Counter:
    return Counter(
        (u.speaker_id, word.start, word.end, word.text)
        for u in utterances
        if not (u.invented or u.unrecognized)
        for word in u.words
    )


def _check_words(
    report: QualityReport, utterances: Sequence[Utterance], interventions: Sequence[Utterance]
) -> None:
    before, after = _word_keys(utterances), _word_keys(interventions)
    lost = before - after
    doubled = after - before
    report.facts.append(f"Mots reconnus : {sum(before.values())}")
    _detail(
        report,
        "Mots perdus au découpage",
        [f"« {text.strip()} » ({speaker})" for speaker, _, _, text in lost.elements()],
    )
    _detail(
        report,
        "Mots en double ou attribués au mauvais joueur",
        [f"« {text.strip()} » ({speaker})" for speaker, _, _, text in doubled.elements()],
    )


def _check_speakers(
    report: QualityReport, session: SessionInfo, interventions: Sequence[Utterance]
) -> None:
    unknown = sorted({u.speaker_id for u in interventions} - set(session.participants))
    _detail(report, "Voix de personnes absentes de la liste des participants", unknown)


def _check_times(
    report: QualityReport, session: SessionInfo, interventions: Sequence[Utterance], clock: _Clock
) -> None:
    problems: list[str] = []
    earliest = session.started_at - _SESSION_MARGIN
    latest = session.ended_at + _SESSION_MARGIN
    for u in interventions:
        where = f"{u.speaker_name} à {clock(u.start)}"
        if u.end < u.start:
            problems.append(f"{where} : fin avant le début")
        if u.start < earliest or u.end > latest:
            problems.append(f"{where} : hors des horaires de la session")
        words = u.words
        if any(later.start < earlier.start for earlier, later in itertools.pairwise(words)):
            problems.append(f"{where} : mots dans le désordre")
        if words and (words[0].start < u.start or max(w.end for w in words) > u.end):
            problems.append(f"{where} : mots hors de l'intervention")
    if any(b.start < a.start for a, b in itertools.pairwise(interventions)):
        problems.append("interventions pas triées par heure de début")
    _detail(report, "Horodatages incohérents", problems)
    # Heures douteuses mais cohérentes : un constat, pas une alerte (Whisper n'a pas su
    # mieux faire, rien n'est perdu)
    doubtful = sum(1 for u in interventions if timing_doubts(u))
    report.facts.append(f"Horodatages incertains : {doubtful} (signalés à leur place)")


def _check_overlaps(
    report: QualityReport,
    interventions: Sequence[Utterance],
    overlaps: Sequence[Overlap | None],
    clock: _Clock,
) -> None:
    problems: list[str] = []
    if len(overlaps) != len(interventions):
        problems.append("nombre de chevauchements différent du nombre d'interventions")
    counted = 0
    for u, overlap in zip(interventions, overlaps, strict=False):
        if overlap is None:
            continue
        counted += 1
        where = f"{u.speaker_name} à {clock(u.start)}"
        if overlap.duration < MIN_OVERLAP:
            problems.append(f"{where} : chevauchement trop court pour être signalé")
        if overlap.duration > (u.end - u.start) + timedelta(milliseconds=1):
            problems.append(f"{where} : chevauchement plus long que l'intervention")
        if u.speaker_name in overlap.speakers:
            problems.append(f"{where} : chevauchement avec soi-même")
    report.facts.append(f"Chevauchements signalés : {counted}")
    _detail(report, "Chevauchements incohérents", problems)


def _check_duplicates(
    report: QualityReport, interventions: Sequence[Utterance], clock: _Clock
) -> None:
    seen: dict[tuple[str, str], list[Utterance]] = {}
    doubles: list[str] = []
    for u in interventions:
        if u.unrecognized or u.invented or not u.text:
            continue
        key = (u.speaker_id, _SPACES.sub(" ", u.text.lower()).strip())
        for earlier in seen.get(key, []):
            if abs(u.start - earlier.start) <= _DUPLICATE_WINDOW:
                doubles.append(f"{u.speaker_name} à {clock(u.start)} : « {u.text[:60]} »")
                break
        seen.setdefault(key, []).append(u)
    _detail(report, "Répliques en double", doubles)
