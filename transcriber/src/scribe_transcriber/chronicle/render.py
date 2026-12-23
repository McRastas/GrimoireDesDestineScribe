"""Mise en forme de la chronique en Markdown (lisible sur Discord et sur GitHub)."""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import groupby
from zoneinfo import ZoneInfo

from ..models import SessionInfo, Utterance

_MARKDOWN_SPECIAL = re.compile(r"([\\*_~`|>#])")
# Deux espaces en fin de ligne : retour à la ligne en Markdown, invisible dans le texte brut
_LINE_BREAK = "  "
# Une réplique qui commence au moins 1 s avant la fin de celle d'un autre joueur est marquée
# « en même temps » ; la marge absorbe l'imprécision des horodatages de Whisper
OVERLAP_TOLERANCE = timedelta(seconds=1)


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


def speaker_names(session: SessionInfo, utterances: Sequence[Utterance]) -> list[str]:
    """Participants par ordre de première prise de parole, puis ceux qui n'ont rien dit
    d'intelligible. ``dict.fromkeys`` dédoublonne en gardant l'ordre."""
    in_order = dict.fromkeys(utterance.speaker_name for utterance in utterances)
    in_order.update(dict.fromkeys(session.participants.values()))
    return list(in_order)


def simultaneous_flags(utterances: Sequence[Utterance]) -> list[bool]:
    """Pour chaque réplique : commence-t-elle avant la fin de celle d'un autre joueur ?"""
    latest_end: dict[str, datetime] = {}
    flags: list[bool] = []
    for utterance in utterances:
        flags.append(
            any(
                end - utterance.start >= OVERLAP_TOLERANCE
                for speaker, end in latest_end.items()
                if speaker != utterance.speaker_id
            )
        )
        previous = latest_end.get(utterance.speaker_id, utterance.end)
        latest_end[utterance.speaker_id] = max(previous, utterance.end)
    return flags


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
) -> str:
    """``block_minutes`` > 0 : répliques groupées par tranches, « texte (joueur) ».
    0 : une ligne par réplique, « [heure] joueur : texte »."""
    started = session.started_at.astimezone(tz)
    ended = session.ended_at.astimezone(tz)
    names = ", ".join(escape_markdown(name) for name in speaker_names(session, utterances))

    lines = [
        f"# 📜 Chronique du {started:%d/%m/%Y} — {escape_markdown(session.channel_name)}",
        "",
        f"- **Horaires** : {started:%H:%M} → {ended:%H:%M} ({format_duration(session.duration)})",
        f"- **Participants** : {names}",
    ]
    if session.not_recorded:
        count = session.not_recorded
        lines.append(
            f"- **Non enregistrés** : {count} participant{'s' if count > 1 else ''}, "
            "dont les paroles n'apparaissent pas"
        )
    lines += [f"- **Répliques** : {len(utterances)}", "", "---", ""]
    if not utterances:
        lines.append("*Aucune parole n'a pu être retranscrite.*")
    elif block_minutes:
        lines += _render_blocks(utterances, tz, block_minutes)
    else:
        lines += _render_lines(utterances, tz)

    return "\n".join(lines).rstrip() + "\n"


def _render_blocks(utterances: Sequence[Utterance], tz: ZoneInfo, minutes: int) -> list[str]:
    """Les tranches sans aucune réplique sont sautées. ``groupby`` suppose les répliques
    triées par heure de début, ce que garantit ``build_utterances``."""
    width = timedelta(minutes=minutes)
    lines: list[str] = []
    for start, block in groupby(
        zip(utterances, simultaneous_flags(utterances), strict=True),
        key=lambda pair: window_start(pair[0].start.astimezone(tz), minutes),
    ):
        lines.append(f"**[{start:%H:%M} - {start + width:%H:%M}]**{_LINE_BREAK}")
        for utterance, simultaneous in block:
            who = escape_markdown(utterance.speaker_name)
            if simultaneous:
                who += ", en même temps"
            lines.append(f"{utterance.text} ({who}){_LINE_BREAK}")
        lines.append("")
    return lines


def _render_lines(utterances: Sequence[Utterance], tz: ZoneInfo) -> list[str]:
    lines: list[str] = []
    for utterance, simultaneous in zip(utterances, simultaneous_flags(utterances), strict=True):
        timestamp = utterance.start.astimezone(tz)
        speaker = escape_markdown(utterance.speaker_name)
        marker = " (en même temps)" if simultaneous else ""
        lines += [f"**[{timestamp:%H:%M}] {speaker}**{marker} : {utterance.text}", ""]
    return lines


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
