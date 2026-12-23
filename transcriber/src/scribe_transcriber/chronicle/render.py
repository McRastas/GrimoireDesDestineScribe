"""Mise en forme de la chronique en Markdown.

Format « hybride » : des tranches horaires pour s'y retrouver, et chaque réplique avec son
heure de début et de fin, à la seconde. Il se lit bien, et se prête à une relecture par
une intelligence artificielle : l'ordre exact des questions et des réponses, les
interruptions et le moment à réécouter dans l'audio y figurent.

    # Chronique du 21/12/2026 — COMPLOT

    - Début : 18:07:38
    - Fin : 18:43:12
    ...

    ---

    ## 18:10 – 18:15

    **[18:11:02 → 18:11:18] Ohko**
    Alors, Lérios s'est fait taguer son orphelinat.

    **[18:12:52 → 18:12:59] McRastas**
    [Chevauchement avec Ohko : 1 seconde]
    Oui, quelques petites blagues de gamins, rien de grave.

Le texte est celui de Whisper, seulement débarrassé de ses défauts connus (voir
``transcription/cleanup.py``) : aucune correction de fond à cette étape. Corriger les noms
propres ou reconstituer le récit relève d'un traitement à part, avec le contexte de la
campagne.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import groupby
from zoneinfo import ZoneInfo

from ..models import SessionInfo, Utterance

_MARKDOWN_SPECIAL = re.compile(r"([\\*_~`|>#])")
# Deux espaces en fin de ligne : retour à la ligne en Markdown, invisible dans le texte brut
_LINE_BREAK = "  "
# Une réplique qui commence au moins 1 s avant la fin de celle d'un autre joueur est un
# chevauchement ; la marge absorbe l'imprécision des horodatages de Whisper
OVERLAP_TOLERANCE = timedelta(seconds=1)
# Langues de Whisper les plus probables ici ; les autres restent en code (« pt », « nl »…)
_LANGUAGE_NAMES = {
    "fr": "Français",
    "en": "Anglais",
    "es": "Espagnol",
    "de": "Allemand",
    "it": "Italien",
}


def escape_markdown(text: str) -> str:
    """Évite qu'un pseudo comme « *Lyra* » casse la mise en forme."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", text)


def format_duration(duration: timedelta) -> str:
    total_minutes = int(duration.total_seconds() // 60)
    if total_minutes < 1:
        return "moins d'une minute"
    hours, minutes = divmod(total_minutes, 60)
    if hours == 0:
        return f"{minutes} min"
    return f"{hours} h" if minutes == 0 else f"{hours} h {minutes:02d} min"


def format_seconds(duration: timedelta) -> str:
    """Durée courte, arrondie à la seconde et jamais nulle : « 1 seconde », « 1 min 05 s »."""
    total = max(1, round(duration.total_seconds()))
    if total < 60:
        return f"{total} seconde{'s' if total > 1 else ''}"
    minutes, seconds = divmod(total, 60)
    return f"{minutes} min {seconds:02d} s"


def speaker_names(session: SessionInfo, utterances: Sequence[Utterance]) -> list[str]:
    """Participants par ordre de première prise de parole, puis ceux qui n'ont rien dit
    d'intelligible. ``dict.fromkeys`` dédoublonne en gardant l'ordre."""
    in_order = dict.fromkeys(utterance.speaker_name for utterance in utterances)
    in_order.update(dict.fromkeys(session.participants.values()))
    return list(in_order)


@dataclass(frozen=True, slots=True)
class Overlap:
    """Une réplique commencée pendant que d'autres joueurs parlaient encore."""

    speakers: tuple[str, ...]
    """Joueurs qui parlaient déjà, dans l'ordre où ils avaient commencé."""

    duration: timedelta
    """Temps pendant lequel les voix se sont superposées."""


def find_overlaps(utterances: Sequence[Utterance]) -> list[Overlap | None]:
    """Pour chaque réplique : qui parlait encore quand elle a commencé, et pendant combien
    de temps. ``None`` si personne d'autre ne parlait.

    Seule la réplique qui coupe la parole est marquée, pas celle qui est coupée. Suppose les
    répliques triées par heure de début, ce que garantit ``build_utterances``.
    """
    # Pour chaque joueur, celle de ses répliques qui finit le plus tard jusqu'ici
    latest: dict[str, Utterance] = {}
    overlaps: list[Overlap | None] = []
    for utterance in utterances:
        still_talking = sorted(
            (
                other
                for speaker, other in latest.items()
                if speaker != utterance.speaker_id
                and other.end - utterance.start >= OVERLAP_TOLERANCE
            ),
            key=lambda other: other.start,
        )
        if still_talking:
            shared = max(min(other.end, utterance.end) - utterance.start for other in still_talking)
            overlaps.append(Overlap(tuple(o.speaker_name for o in still_talking), shared))
        else:
            overlaps.append(None)
        previous = latest.get(utterance.speaker_id)
        if previous is None or utterance.end > previous.end:
            latest[utterance.speaker_id] = utterance
    return overlaps


def format_overlap(overlap: Overlap) -> str:
    """« [Chevauchement avec Ohko : 1 seconde] », « [Chevauchement avec Ohko et Lift : …] »."""
    names = [escape_markdown(name) for name in overlap.speakers]
    who = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} et {names[-1]}"
    return f"[Chevauchement avec {who} : {format_seconds(overlap.duration)}]"


def window_start(moment: datetime, minutes: int) -> datetime:
    """Début de la tranche de ``minutes`` minutes qui contient ``moment``, calée sur
    l'horloge : avec 5 minutes, 21:24:59 tombe dans la tranche de 21:20."""
    midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    width = timedelta(minutes=minutes)
    return midnight + (moment - midnight) // width * width


def render_markdown(
    session: SessionInfo,
    utterances: Sequence[Utterance],
    tz: ZoneInfo,
    *,
    block_minutes: int = 5,
    model: str | None = None,
    language: str | None = None,
) -> str:
    """Chronique complète : en-tête, puis les répliques.

    ``block_minutes`` > 0 : répliques groupées par tranches horaires de cette taille,
    chacune sous un titre « ## 18:10 – 18:15 ». 0 : les répliques se suivent, sans tranches.
    ``model`` et ``language`` (« fr ») sont rappelés dans l'en-tête quand ils sont donnés.
    """
    lines = [*_render_header(session, utterances, tz, model, language), "", "---", ""]
    overlaps = find_overlaps(utterances)
    if not utterances:
        lines.append("*Aucune parole n'a pu être retranscrite.*")
    elif block_minutes:
        lines += _render_blocks(utterances, overlaps, tz, block_minutes)
    else:
        for utterance, overlap in zip(utterances, overlaps, strict=True):
            lines += _render_utterance(utterance, overlap, tz)
    return "\n".join(lines).rstrip() + "\n"


def _render_header(
    session: SessionInfo,
    utterances: Sequence[Utterance],
    tz: ZoneInfo,
    model: str | None,
    language: str | None,
) -> list[str]:
    started = session.started_at.astimezone(tz)
    ended = session.ended_at.astimezone(tz)
    # Une partie qui finit après minuit : la date de fin est précisée
    end_format = "%H:%M:%S" if ended.date() == started.date() else "%d/%m/%Y %H:%M:%S"
    names = ", ".join(escape_markdown(name) for name in speaker_names(session, utterances))
    lines = [
        f"# Chronique du {started:%d/%m/%Y} — {escape_markdown(session.channel_name)}",
        "",
        f"- Début : {started:%H:%M:%S}",
        f"- Fin : {ended.strftime(end_format)}",
        f"- Durée : {format_duration(session.duration)}",
        f"- Participants : {names}",
    ]
    if session.not_recorded:
        count = session.not_recorded
        lines.append(
            f"- Non enregistrés : {count} participant{'s' if count > 1 else ''}, "
            "dont les paroles n'apparaissent pas"
        )
    lines.append(f"- Répliques : {len(utterances)}")
    if language:
        lines.append(f"- Langue : {_LANGUAGE_NAMES.get(language, language)}")
    if model:
        lines.append(f"- Modèle de transcription : {model}")
    return lines


def _render_blocks(
    utterances: Sequence[Utterance],
    overlaps: Sequence[Overlap | None],
    tz: ZoneInfo,
    minutes: int,
) -> list[str]:
    """Une tranche par titre, séparées par un trait. Les tranches sans aucune réplique sont
    sautées. ``groupby`` suppose les répliques triées par heure de début."""
    width = timedelta(minutes=minutes)
    lines: list[str] = []
    blocks = groupby(
        zip(utterances, overlaps, strict=True),
        key=lambda pair: window_start(pair[0].start.astimezone(tz), minutes),
    )
    for index, (start, block) in enumerate(blocks):
        if index:
            lines += ["---", ""]
        lines += [f"## {start:%H:%M} – {start + width:%H:%M}", ""]
        for utterance, overlap in block:
            lines += _render_utterance(utterance, overlap, tz)
    return lines


def _render_utterance(utterance: Utterance, overlap: Overlap | None, tz: ZoneInfo) -> list[str]:
    """« **[18:12:52 → 18:12:59] McRastas** », le chevauchement s'il y en a un, puis le
    texte, et une ligne vide pour séparer de la réplique suivante."""
    start = utterance.start.astimezone(tz)
    end = utterance.end.astimezone(tz)
    speaker = escape_markdown(utterance.speaker_name)
    lines = [f"**[{start:%H:%M:%S} → {end:%H:%M:%S}] {speaker}**{_LINE_BREAK}"]
    if overlap is not None:
        lines.append(f"{format_overlap(overlap)}{_LINE_BREAK}")
    return [*lines, utterance.text, ""]


def render_summary(session: SessionInfo, tz: ZoneInfo) -> str:
    """Message court publié avec le fichier joint (limite Discord : 2 000 caractères)."""
    started = session.started_at.astimezone(tz)
    count = len(session.participants)
    return (
        f"📜 **Chronique du {started:%d/%m/%Y}** · {escape_markdown(session.channel_name)} · "
        f"{format_duration(session.duration)} · {count} participant{'s' if count > 1 else ''}\n"
        "La transcription complète est dans le fichier joint."
    )


def transcript_filename(session: SessionInfo, tz: ZoneInfo) -> str:
    return f"chronique-{session.started_at.astimezone(tz):%Y-%m-%d-%Hh%M}.md"
