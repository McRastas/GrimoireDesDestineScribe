"""Découpage de la partie en passages que le modèle peut lire d'un coup.

Un modèle local lit peu à la fois : sa fenêtre de contexte compte souvent 4 096 jetons
(c'est le réglage par défaut d'Ollama), consigne et réponse comprises. Chaque passage est
donc calculé pour y tenir, avec le contexte de campagne et la réponse attendue. Des
passages courts ont un autre avantage : le modèle y oublie moins et y invente moins.

Une ligne de passage : « [18:12:52] McRastas : Vous entrez dans la taverne. »
Les phrases que Whisper a inventées sur du silence, et la voix sans texte, n'y figurent pas.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..models import Utterance

# Prudent pour le français : la plupart des modèles lisent 3,5 à 4 caractères par jeton
CHARS_PER_TOKEN = 3.0
# Marge pour les écarts entre notre estimation et le compte du modèle
SAFETY_TOKENS = 200
# Même avec une grande fenêtre, une scène de plus de 20 minutes se résume mal
MAX_BLOCK_MINUTES = 20
# En dessous, le passage est trop court pour raconter quoi que ce soit
MIN_BLOCK_CHARS = 1000


@dataclass(frozen=True, slots=True)
class Block:
    """Un passage de la partie, tel que le modèle le lira."""

    start: datetime
    end: datetime
    lines: tuple[str, ...]
    spoken: str
    """Seulement ce qui a été dit, sans heures ni noms : pour vérifier les répliques citées."""

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def transcript_line(intervention: Utterance, tz: ZoneInfo) -> str:
    clock = f"{intervention.start.astimezone(tz):%H:%M:%S}"
    return f"[{clock}] {intervention.speaker_name} : {intervention.text}"


def narratable(interventions: Sequence[Utterance]) -> list[Utterance]:
    """Ce que le modèle doit lire : ni phrase inventée par Whisper, ni voix sans texte."""
    return [u for u in interventions if not (u.invented or u.unrecognized) and u.text.strip()]


def budget_chars(context_tokens: int, fixed_chars: int, max_output_tokens: int) -> int:
    """Caractères de transcription qui tiennent dans la fenêtre, à côté de ``fixed_chars``
    (consigne, contexte) et de la réponse attendue."""
    tokens = context_tokens - max_output_tokens - SAFETY_TOKENS - fixed_chars / CHARS_PER_TOKEN
    return int(tokens * CHARS_PER_TOKEN)


def split_blocks(
    interventions: Sequence[Utterance],
    tz: ZoneInfo,
    *,
    budget: int,
    max_minutes: int = MAX_BLOCK_MINUTES,
) -> list[Block]:
    """Passages successifs de ``budget`` caractères et ``max_minutes`` minutes au plus."""
    blocks: list[Block] = []
    lines: list[str] = []
    spoken: list[str] = []
    size = 0
    start = end = None
    limit = timedelta(minutes=max_minutes)
    for intervention in sorted(narratable(interventions), key=lambda u: u.start):
        line = transcript_line(intervention, tz)
        if (
            start is not None
            and end is not None
            and (size + len(line) + 1 > budget or intervention.start - start >= limit)
        ):
            blocks.append(Block(start, end, tuple(lines), "\n".join(spoken)))
            lines, spoken, size, start, end = [], [], 0, None, None
        if start is None:
            start = intervention.start
        end = intervention.end if end is None else max(end, intervention.end)
        lines.append(line)
        spoken.append(intervention.text)
        size += len(line) + 1
    if start is not None and end is not None:
        blocks.append(Block(start, end, tuple(lines), "\n".join(spoken)))
    return blocks
