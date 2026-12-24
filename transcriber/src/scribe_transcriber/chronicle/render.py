"""Mise en forme de la chronique en Markdown.

Format « hybride » : des tranches horaires pour s'y retrouver, et chaque intervention avec
son heure de début et de fin, à la milliseconde. Il se lit bien, et se prête à une
relecture par une intelligence artificielle : l'ordre exact des échanges, les
chevauchements et le moment à réécouter dans l'audio y figurent.

    # Chronique du 21/12/2026 — COMPLOT

    - Début : 18:07:38
    ...

    ---

    ## 18:10 – 18:15

    **[18:11:02.340 → 18:11:09.120] Ohko**
    Alors, Lérios s'est fait taguer son orphelinat.

    **[18:12:52.410 → 18:12:59.030] McRastas**
    [Chevauchement avec Ohko : 0,6 s]
    Oui, quelques petites blagues de gamins, rien de grave.

Le texte est celui de Whisper. Ce que Whisper a pu inventer n'est jamais effacé en
silence : signalé entre crochets, à sa place, comme une heure douteuse (« Horodatage
incertain », voir timing.py). Corriger les noms propres ou reconstituer le récit relève
d'un traitement à part, avec le contexte de la campagne.
"""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import groupby
from zoneinfo import ZoneInfo

from ..models import SessionInfo, Utterance
from .overlaps import MIN_OVERLAP, Overlap, find_overlaps
from .quality import QualityReport
from .timing import timing_doubts

_MARKDOWN_SPECIAL = re.compile(r"([\\*_~`|>#])")
# Deux espaces en fin de ligne : retour à la ligne en Markdown, invisible dans le texte brut
_LINE_BREAK = "  "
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
    """Durée courte au dixième de seconde, à la française : « 0,4 s », « 1 min 05 s »."""
    seconds = duration.total_seconds()
    if seconds < 59.95:
        return f"{seconds:.1f} s".replace(".", ",")
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest:02d} s"


def format_clock(moment: datetime, tz: ZoneInfo) -> str:
    """« 18:12:52.340 » : heure à la milliseconde, dans le fuseau de la chronique."""
    local = moment.astimezone(tz)
    return f"{local:%H:%M:%S}.{local.microsecond // 1000:03d}"


def format_overlap(overlap: Overlap) -> str:
    """« [Chevauchement avec Ohko : 1,2 s] », « [Chevauchement potentiel avec … : …] »."""
    names = [escape_markdown(name) for name in overlap.speakers]
    who = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} et {names[-1]}"
    kind = "Chevauchement" if overlap.certain else "Chevauchement potentiel"
    return f"[{kind} avec {who} : {format_seconds(overlap.duration)}]"


def format_timing_doubts(doubts: Sequence[str]) -> str:
    """« [Horodatage incertain : durée nulle] », plusieurs raisons séparées par « ; »."""
    return f"[Horodatage incertain : {' ; '.join(doubts)}]"


def speaker_names(session: SessionInfo, utterances: Sequence[Utterance]) -> list[str]:
    """Participants par ordre de première prise de parole, puis ceux qui n'ont rien dit
    d'intelligible. ``dict.fromkeys`` dédoublonne en gardant l'ordre."""
    in_order = dict.fromkeys(
        utterance.speaker_name for utterance in utterances if not utterance.invented
    )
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
    interventions: Sequence[Utterance],
    tz: ZoneInfo,
    *,
    block_minutes: int = 5,
    model: str | None = None,
    language: str | None = None,
    overlaps: Sequence[Overlap | None] | None = None,
    speech_detected: bool = False,
    raw_file: str | None = None,
    quality: QualityReport | None = None,
) -> str:
    """Chronique complète : en-tête, interventions, puis contrôle qualité s'il est donné.

    ``block_minutes`` > 0 : interventions groupées par tranches horaires de cette taille,
    chacune sous un titre « ## 18:10 – 18:15 ». 0 : elles se suivent, sans tranches.
    ``overlaps`` : un élément par intervention (voir overlaps.find_overlaps) ; calculés
    ici d'après les mots s'ils ne sont pas donnés. ``speech_detected`` : ils l'ont été
    d'après la voix détectée sur chaque piste. ``raw_file`` : nom de la transcription brute.
    """
    if overlaps is None:
        overlaps = find_overlaps(interventions)
    header = _render_header(
        session, interventions, tz, model, language, speech_detected, raw_file, quality
    )
    lines = [*header, "", "---", ""]
    if not interventions:
        lines.append("*Aucune parole n'a pu être retranscrite.*")
    elif block_minutes:
        lines += _render_blocks(interventions, overlaps, tz, block_minutes)
    else:
        for intervention, overlap in zip(interventions, overlaps, strict=True):
            lines += _render_intervention(intervention, overlap, tz)
    if quality is not None:
        lines += _render_quality(quality)
    return "\n".join(lines).rstrip() + "\n"


def _render_header(
    session: SessionInfo,
    interventions: Sequence[Utterance],
    tz: ZoneInfo,
    model: str | None,
    language: str | None,
    speech_detected: bool,
    raw_file: str | None,
    quality: QualityReport | None,
) -> list[str]:
    started = session.started_at.astimezone(tz)
    ended = session.ended_at.astimezone(tz)
    # Une partie qui finit après minuit : la date de fin est précisée
    end_format = "%H:%M:%S" if ended.date() == started.date() else "%d/%m/%Y %H:%M:%S"
    names = ", ".join(escape_markdown(name) for name in speaker_names(session, interventions))
    spoken = sum(1 for u in interventions if not u.invented)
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
    lines.append(f"- Interventions : {spoken}")
    if language:
        lines.append(f"- Langue : {_LANGUAGE_NAMES.get(language, language)}")
    if model:
        lines.append(f"- Modèle de transcription : {model}")
    lines.append(
        "- Horodatage : horloge commune à toutes les pistes, affiché à la milliseconde ; "
        "précision réelle de quelques dixièmes de seconde ; les heures douteuses sont "
        "signalées (« Horodatage incertain »)"
    )
    minimum = format_seconds(MIN_OVERLAP)
    if speech_detected:
        lines.append(f"- Chevauchements : voix détectée sur chaque piste, {minimum} au moins")
    else:
        lines.append(
            f"- Chevauchements : d'après les mots reconnus, {minimum} au moins ; "
            "« potentiel » quand seules les bornes des interventions sont connues"
        )
    if raw_file:
        lines.append(
            f"- Transcription brute : {raw_file} (tout ce que Whisper a produit, sans traitement)"
        )
    if quality is not None:
        lines.append(f"- Contrôle qualité : {quality.summary()}")
    return lines


def _render_blocks(
    interventions: Sequence[Utterance],
    overlaps: Sequence[Overlap | None],
    tz: ZoneInfo,
    minutes: int,
) -> list[str]:
    """Une tranche par titre, séparées par un trait. Les tranches sans aucune intervention
    sont sautées. ``groupby`` suppose les interventions triées par heure de début."""
    width = timedelta(minutes=minutes)
    lines: list[str] = []
    blocks = groupby(
        zip(interventions, overlaps, strict=True),
        key=lambda pair: window_start(pair[0].start.astimezone(tz), minutes),
    )
    for index, (start, block) in enumerate(blocks):
        if index:
            lines += ["---", ""]
        lines += [f"## {start:%H:%M} – {start + width:%H:%M}", ""]
        for intervention, overlap in block:
            lines += _render_intervention(intervention, overlap, tz)
    return lines


def _render_intervention(
    intervention: Utterance, overlap: Overlap | None, tz: ZoneInfo
) -> list[str]:
    """« **[18:12:52.410 → 18:12:59.030] McRastas** », les remarques entre crochets
    (heure douteuse, chevauchement, boucle réduite), puis le texte, et une ligne vide."""
    clock = f"{format_clock(intervention.start, tz)} → {format_clock(intervention.end, tz)}"
    speaker = escape_markdown(intervention.speaker_name)
    lines = [f"**[{clock}] {speaker}**"]
    if doubts := timing_doubts(intervention):
        lines.append(format_timing_doubts(doubts))
    if overlap is not None:
        lines.append(format_overlap(overlap))
    lines += [f"[{note}]" for note in intervention.notes]
    if intervention.invented:
        lines.append(
            "[Phrase probablement inventée par Whisper sur du silence, écartée : "
            f"« {intervention.text} »]"
        )
    elif intervention.unrecognized:
        lines.append("[Voix détectée, mais non transcrite]")
    else:
        lines.append(intervention.text)
    # Retour à la ligne Markdown partout, sauf après la dernière ligne
    return [*(line + _LINE_BREAK for line in lines[:-1]), lines[-1], ""]


def _render_quality(quality: QualityReport) -> list[str]:
    lines = ["---", "", "## Contrôle qualité", ""]
    lines += [f"- {fact}" for fact in quality.facts]
    if quality.alerts:
        lines += ["", "Alertes :", ""]
        lines += [f"- {alert}" for alert in quality.alerts]
    else:
        lines += ["", "Aucune alerte : rien de perdu, rien en double, horodatages cohérents."]
    return [*lines, ""]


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
    """Nom du fichier joint à la publication (le récit, ou la transcription sans récit)."""
    return f"chronique-{session.started_at.astimezone(tz):%Y-%m-%d-%Hh%M}.md"


def thread_title(session: SessionInfo, tz: ZoneInfo) -> str:
    """Nom du fil ou du post de forum : « Chronique du 21/12/2026 — COMPLOT »."""
    started = session.started_at.astimezone(tz)
    return f"Chronique du {started:%d/%m/%Y} — {session.channel_name}"[:100]
