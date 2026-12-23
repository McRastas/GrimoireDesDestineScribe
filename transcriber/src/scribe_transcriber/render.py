"""Mise en forme de la chronique en Markdown (lisible sur Discord et sur GitHub)."""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import groupby
from zoneinfo import ZoneInfo

from .models import SessionInfo, Utterance

_MARKDOWN_SPECIAL = re.compile(r"([\\*_~`|>#])")
# Deux espaces en fin de ligne : retour à la ligne en Markdown, invisible dans le texte brut
_LINE_BREAK = "  "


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
        f"- **Répliques** : {len(utterances)}",
        "",
        "---",
        "",
    ]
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
        utterances, key=lambda utterance: window_start(utterance.start.astimezone(tz), minutes)
    ):
        lines.append(f"**[{start:%H:%M} - {start + width:%H:%M}]**{_LINE_BREAK}")
        lines += [
            f"{utterance.text} ({escape_markdown(utterance.speaker_name)}){_LINE_BREAK}"
            for utterance in block
        ]
        lines.append("")
    return lines


def _render_lines(utterances: Sequence[Utterance], tz: ZoneInfo) -> list[str]:
    lines: list[str] = []
    for utterance in utterances:
        timestamp = utterance.start.astimezone(tz)
        speaker = escape_markdown(utterance.speaker_name)
        lines += [f"**[{timestamp:%H:%M}] {speaker}** : {utterance.text}", ""]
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
