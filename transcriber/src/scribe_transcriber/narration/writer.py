"""Écriture du récit : les passages un par un, puis le résumé.

1. La partie est découpée en passages qui tiennent dans la fenêtre du modèle (blocks.py).
2. Pour chaque passage, le modèle écrit un titre, le récit de ce qui arrive dans le jeu,
   quelques répliques, ce qu'il faut retenir et le hors-jeu utile (prompts.py). Il reçoit
   la fin du récit précédent : la suite reste cohérente. Quand la scène continue, il
   reprend son titre, et les deux passages n'en font qu'une. Une réponse mal formée est
   redemandée une fois.
3. « En bref » résume les récits des passages, par étapes si tout ne tient pas d'un coup.
4. « À retenir » et « Hors-jeu » rassemblent les notes des passages, sans doublon.
5. Contrôles (checks.py) : les répliques introuvables dans la transcription sont écartées,
   les noms propres que le modèle n'a lus nulle part sont signalés.

Une erreur du modèle (serveur éteint, réponses illisibles) lève NarrationError : rien
n'est publié, la session attend la nuit suivante.
"""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from zoneinfo import ZoneInfo

from ..config import NarrationSettings
from ..models import Utterance
from . import prompts
from .blocks import MIN_BLOCK_CHARS, Block, budget_chars, split_blocks
from .checks import names_to_check, normalize, quote_found, vocabulary
from .client import LanguageModel, NarrationError
from .parsing import AnswerFormatError, BlockStory, parse_block_answer

logger = logging.getLogger(__name__)

# Réponse attendue pour un passage, en jetons : récit, répliques et notes
BLOCK_MAX_TOKENS = 1000
# Répliques gardées par scène, même quand elle s'étend sur plusieurs passages
MAX_QUOTES_PER_SCENE = 4
SUMMARY_MAX_TOKENS = 500
SUMMARY_SENTENCES = 5
MAX_NOTES = 30
MAX_OFFGAME = 10


@dataclass(frozen=True, slots=True)
class Scene:
    """Le récit d'un passage où il se passe quelque chose dans le jeu."""

    title: str
    start: datetime
    end: datetime
    story: str
    quotes: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Story:
    """Le récit d'une partie, prêt à mettre en page (document.py)."""

    summary: str
    scenes: tuple[Scene, ...]
    notes: tuple[str, ...]
    offgame: tuple[str, ...]
    model: str
    dropped_quotes: int = 0
    """Répliques écartées : introuvables mot pour mot dans la transcription."""
    names_to_check: tuple[str, ...] = ()


def write_story(
    interventions: Sequence[Utterance],
    *,
    settings: NarrationSettings,
    glossary: tuple[str, ...],
    participants: Sequence[str],
    tz: ZoneInfo,
    model: LanguageModel,
    clock: Callable[[], float] = time.monotonic,
) -> Story:
    """Le récit de la partie. Lève NarrationError si le modèle ne peut pas l'écrire."""
    shared = prompts.context(settings.campaign, glossary)
    fixed = prompts.FIXED_BLOCK_CHARS + len(shared) + prompts.PREVIOUS_CHARS
    budget = budget_chars(settings.context_tokens, fixed, BLOCK_MAX_TOKENS)
    if budget < MIN_BLOCK_CHARS:
        raise NarrationError(
            "La fenêtre du modèle est trop petite pour le contexte de campagne : augmente "
            "SCRIBE_NARRATION_CONTEXT_TOKENS (et le réglage du serveur), ou raccourcis "
            "campagne.md"
        )
    blocks = split_blocks(interventions, tz, budget=budget)
    if not blocks:
        return Story(
            "Aucune réplique n'a été retranscrite pour cette partie.", (), (), (), model.name
        )

    started = clock()
    scenes: list[Scene] = []
    notes: list[str] = []
    offgame: list[str] = []
    dropped = 0
    previous = ""
    for number, block in enumerate(blocks, start=1):
        previous_title = scenes[-1].title if scenes else ""
        written = _write_block(block, shared, previous, previous_title, tz, model)
        quotes = [(text, who) for text, who in written.quotes if quote_found(text, block.spoken)]
        dropped += len(written.quotes) - len(quotes)
        if written.story is not None:
            if scenes and normalize(written.title) == normalize(previous_title):
                scenes[-1] = _continued(scenes[-1], block, written.story, quotes)
            else:
                scene = Scene(written.title, block.start, block.end, written.story, tuple(quotes))
                scenes.append(scene)
            previous = written.story
        notes += written.notes
        offgame += written.offgame
        logger.info(
            "Récit : passage %d/%d (%s – %s) écrit",
            number,
            len(blocks),
            f"{block.start.astimezone(tz):%H:%M}",
            f"{block.end.astimezone(tz):%H:%M}",
        )

    summary = (
        summarize([f"{s.title} : {s.story}" for s in scenes], settings.context_tokens, model)
        if scenes
        else "Il ne s'est rien passé dans le jeu pendant cette partie."
    )
    story = Story(
        summary=summary,
        scenes=tuple(scenes),
        notes=tuple(_unique(notes)[:MAX_NOTES]),
        offgame=tuple(_unique(offgame)[:MAX_OFFGAME]),
        model=model.name,
        dropped_quotes=dropped,
    )
    known = vocabulary(
        [*(u.text for u in interventions), settings.campaign, *glossary, *participants]
    )
    names = names_to_check(_checked_text(story), known)
    logger.info(
        "Récit écrit en %.0f s : %d scènes, %d répliques écartées, %d noms à vérifier",
        clock() - started,
        len(scenes),
        dropped,
        len(names),
    )
    return replace(story, names_to_check=tuple(names))


def _continued(scene: Scene, block: Block, story: str, quotes: list[tuple[str, str]]) -> Scene:
    """La scène, prolongée par le passage suivant (même titre)."""
    return replace(
        scene,
        end=max(scene.end, block.end),
        story=f"{scene.story}\n\n{story}",
        quotes=(*scene.quotes, *quotes)[:MAX_QUOTES_PER_SCENE],
    )


def _write_block(
    block: Block,
    shared: str,
    previous: str,
    previous_title: str,
    tz: ZoneInfo,
    model: LanguageModel,
) -> BlockStory:
    """Le récit d'un passage ; une réponse mal formée est redemandée une fois."""
    title = previous_title[: prompts.PREVIOUS_TITLE_CHARS]
    prompt = prompts.block_prompt(shared, previous, title, block.start, block.end, block.text, tz)
    answer = model.complete(prompts.SYSTEM, prompt, max_tokens=BLOCK_MAX_TOKENS)
    try:
        return parse_block_answer(answer)
    except AnswerFormatError:
        logger.info("Réponse du modèle hors format : passage redemandé")
    answer = model.complete(
        prompts.SYSTEM, prompt + prompts.RETRY_REMINDER, max_tokens=BLOCK_MAX_TOKENS
    )
    try:
        return parse_block_answer(answer)
    except AnswerFormatError as exc:
        raise NarrationError(f"Le modèle ne respecte pas le format demandé ({exc})") from None


def summarize(texts: list[str], context_tokens: int, model: LanguageModel) -> str:
    """Résumé de passages successifs, par étapes si tout ne tient pas dans la fenêtre :
    résumés de groupes de passages, puis résumé de ces résumés."""
    budget = budget_chars(context_tokens, prompts.FIXED_SUMMARY_CHARS, SUMMARY_MAX_TOKENS)
    level = texts
    while True:
        groups = _pack(level, budget)
        final = len(groups) == 1
        sentences = SUMMARY_SENTENCES if final else 3
        summaries = [
            model.complete(
                prompts.SYSTEM,
                prompts.summary_prompt(group, sentences),
                max_tokens=SUMMARY_MAX_TOKENS,
            ).strip()
            for group in groups
        ]
        if final:
            return summaries[0]
        if sum(map(len, summaries)) >= sum(map(len, level)):
            raise NarrationError("Le résumé ne raccourcit pas le récit : fenêtre trop petite ?")
        level = summaries


def _pack(texts: list[str], budget: int) -> list[list[str]]:
    """Groupes de textes successifs qui tiennent chacun dans ``budget`` caractères."""
    groups: list[list[str]] = []
    size = 0
    for text in texts:
        text = text if len(text) <= budget else text[: budget - 1] + "…"
        if groups and size + len(text) + 2 <= budget:
            groups[-1].append(text)
            size += len(text) + 2
        else:
            groups.append([text])
            size = len(text)
    return groups or [[]]


def _unique(items: list[str]) -> list[str]:
    """Sans doublon (accents, majuscules et ponctuation mis à part), dans l'ordre."""
    seen: set[str] = set()
    kept = []
    for item in items:
        key = normalize(item)
        if key and key not in seen:
            seen.add(key)
            kept.append(item)
    return kept


def _checked_text(story: Story) -> str:
    """Ce qui est passé au contrôle des noms : tout ce que le modèle a écrit."""
    lines = [story.summary]
    for scene in story.scenes:
        lines += [scene.title, scene.story]
    lines += [f"- {item}" for item in (*story.notes, *story.offgame)]
    return "\n".join(lines)
