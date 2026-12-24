"""Mise en page du récit, en Markdown : c'est le fichier publié.

    # Chronique du 21/12/2026 — COMPLOT

    - De 18:07 à 21:12 (3 h 05), avec Ohko, McRastas
    - Récit écrit par un modèle de langage local (…) à partir de la transcription : …

    ## En bref
    Trois à cinq phrases.

    ## Titre de la scène (18:07 – 18:22)
    Le récit du passage.

    > « Réplique marquante » — Personnage

    ## À retenir
    ## Hors-jeu

Chaque titre de niveau 2 (« ## ») commence un message quand le récit est publié dans un
fil (voir chronicle/publish.py). Le fichier peut être retouché à la main avant
publication : il est publié tel quel.
"""

from zoneinfo import ZoneInfo

from ..chronicle import escape_markdown, format_duration
from ..models import SessionInfo
from .writer import Story


def render_story(story: Story, session: SessionInfo, tz: ZoneInfo) -> str:
    started = session.started_at.astimezone(tz)
    ended = session.ended_at.astimezone(tz)
    names = ", ".join(escape_markdown(name) for name in session.participants.values())
    head = [
        f"# Chronique du {started:%d/%m/%Y} — {escape_markdown(session.channel_name)}",
        "",
        f"- De {started:%H:%M} à {ended:%H:%M} ({format_duration(session.duration)})"
        + (f", avec {names}" if names else ""),
    ]
    if session.not_recorded:
        count = session.not_recorded
        plural = "s" if count > 1 else ""
        head.append(f"- Non enregistrés : {count} participant{plural}, absent{plural} du récit")
    head += [
        f"- Récit écrit par un modèle de langage local ({escape_markdown(story.model)}) à "
        "partir de la transcription : il peut se tromper, et le hors-jeu personnel n'y figure pas",
        "",
        "## En bref",
        "",
        story.summary.strip(),
    ]

    sections = []
    for scene in story.scenes:
        clock = f"{scene.start.astimezone(tz):%H:%M} – {scene.end.astimezone(tz):%H:%M}"
        lines = [f"## {escape_markdown(scene.title)} ({clock})", "", scene.story.strip()]
        if scene.quotes:
            lines.append("")
            lines += [f"> « {text} »" + (f" — {who}" if who else "") for text, who in scene.quotes]
        sections.append("\n".join(lines))
    if story.notes:
        sections.append("## À retenir\n\n" + "\n".join(f"- {item}" for item in story.notes))
    if story.offgame:
        sections.append("## Hors-jeu\n\n" + "\n".join(f"- {item}" for item in story.offgame))

    blocks = ["\n".join(head), *sections, f"*{control_line(story)}*"]
    return "\n\n".join(blocks) + "\n"


def control_line(story: Story) -> str:
    """Ce que le contrôle automatique a relevé, en une ligne."""
    remarks = []
    if story.dropped_quotes:
        count = story.dropped_quotes
        plural = "s" if count > 1 else ""
        remarks.append(
            f"{count} réplique{plural} écartée{plural}, introuvable{plural} mot pour mot "
            "dans la transcription"
        )
    if story.names_to_check:
        remarks.append(f"noms à vérifier : {', '.join(story.names_to_check)}")
    return "Contrôle automatique : " + (" ; ".join(remarks) if remarks else "rien à signaler")
