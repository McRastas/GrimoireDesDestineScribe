"""Lecture de la réponse du modèle pour un passage.

Le format est imposé (voir prompts.ANSWER_FORMAT), mais un modèle local s'en écarte un
peu : rubriques en gras (« **TITRE :** »), sans accents (« RECIT »), puces variées. La
lecture est donc tolérante sur la forme, stricte sur le fond : sans titre ni récit, la
réponse est refusée et le passage redemandé.
"""

import re
import unicodedata
from dataclasses import dataclass

# Rubrique (sans accents, en majuscules) → champ
_LABELS = {
    "TITRE": "title",
    "RECIT": "story",
    "REPLIQUES": "quotes",
    "A RETENIR": "notes",
    "HORS-JEU": "offgame",
    "HORS JEU": "offgame",
}
_LABEL_LINE = re.compile(r"^([A-Za-zÀ-ÿ -]{4,12}?)\s*:\s*(.*)$")
# « (aucun) », « aucune », « (rien) », « néant »… : rubrique vide
_EMPTY = re.compile(r"^\(?\s*(aucun|aucune|rien|néant|neant|n/a|-)\s*\)?\.?$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-•*–]|\d+[.)])\s*")
_QUOTE = re.compile(r"^[«\"“]\s*(.+?)\s*[»\"”]\s*(?:[—–-]+\s*(.*))?$")


class AnswerFormatError(ValueError):
    """La réponse ne suit pas le format demandé."""


@dataclass(frozen=True, slots=True)
class BlockStory:
    """Ce que le modèle a écrit pour un passage."""

    title: str
    story: str | None
    """None : il ne se passe rien dans le jeu (passage hors-jeu)."""
    quotes: tuple[tuple[str, str], ...]
    """(réplique, personnage), telles que le modèle les cite : à vérifier."""
    notes: tuple[str, ...]
    offgame: tuple[str, ...]


def parse_block_answer(answer: str) -> BlockStory:
    """Rubriques de la réponse. Lève AnswerFormatError s'il manque titre et récit."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in answer.replace("\r\n", "\n").split("\n"):
        label = _label(line)
        if label is not None:
            current, rest = label
            sections[current] = [rest] if rest else []
        elif current is not None:
            sections[current].append(line)

    title = _first_line(sections.get("title", []))
    story = _paragraphs(sections.get("story", []))
    if not title and story is None:
        raise AnswerFormatError("ni TITRE ni RÉCIT dans la réponse")
    return BlockStory(
        title=title or "Suite de la partie",
        story=story,
        quotes=tuple(_quotes(sections.get("quotes", []))),
        notes=tuple(_items(sections.get("notes", []))),
        offgame=tuple(_items(sections.get("offgame", []))),
    )


def _label(line: str) -> tuple[str, str] | None:
    """« **RÉCIT :** il était une fois » → ("story", "il était une fois")."""
    cleaned = line.strip().strip("*#_").strip()
    match = _LABEL_LINE.match(cleaned)
    if match is None:
        return None
    key = _without_accents(match.group(1)).upper().strip()
    field = _LABELS.get(key)
    if field is None:
        return None
    return field, match.group(2).strip().strip("*_").strip()


def _first_line(lines: list[str]) -> str:
    for line in lines:
        text = line.strip().strip('*_"«»').strip()
        if text and not _EMPTY.match(text):
            return text[:80]
    return ""


def _paragraphs(lines: list[str]) -> str | None:
    text = "\n".join(line.rstrip() for line in lines).strip()
    if not text or _EMPTY.match(text):
        return None
    # Pas plus d'une ligne vide entre deux paragraphes
    return re.sub(r"\n{3,}", "\n\n", text)


def _items(lines: list[str]) -> list[str]:
    items = []
    for line in lines:
        text = _BULLET.sub("", line).strip()
        if text and not _EMPTY.match(text) and not text.startswith("("):
            items.append(text)
    return items


def _quotes(lines: list[str]) -> list[tuple[str, str]]:
    quotes = []
    for item in _items(lines):
        match = _QUOTE.match(item)
        if match:
            quotes.append((match.group(1).strip(), (match.group(2) or "").strip()))
    return quotes


def _without_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))
