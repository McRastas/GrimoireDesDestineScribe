"""Nettoyage du texte brut produit par Whisper.

Règles volontairement simples et prévisibles. La vraie mise au propre (style,
séparation jeu et hors-jeu) viendra d'une passe par un modèle de langage.
"""

import re

# Hésitations courantes à l'oral, avec la ponctuation qui les suit éventuellement
_FILLERS = re.compile(r"\b(?:euh+|heu+|hum+|hmm+|mmh+)\b[,.…]*\s*", re.IGNORECASE)

# Phrases que Whisper invente sur du silence ou du bruit, apprises sur des vidéos sous-titrées.
# Un morceau qui en contient une est entièrement écarté.
_HALLUCINATIONS = (
    re.compile(r"amara\.org", re.IGNORECASE),
    re.compile(r"sous-titr(?:age|es?|é)", re.IGNORECASE),
    re.compile(r"merci d'avoir regardé", re.IGNORECASE),
    re.compile(r"abonnez-vous", re.IGNORECASE),
)

# Boucle de Whisper : le même bout de phrase (5 caractères ou plus, suivi d'un espace ou
# d'une ponctuation) répété au moins 4 fois de suite. Trois fois reste naturel à l'oral
# (« non, non, non »), au-delà c'est presque toujours une boucle.
_REPEATED_PHRASE = re.compile(r"(\b[^\W\d_].{4,}?[\s,.!?…]+)\1{3,}", re.IGNORECASE)

_SPACES = re.compile(r"\s{2,}")
_LEADING_PUNCTUATION = re.compile(r"^[\s,.;:…]+")


def is_hallucination(text: str) -> bool:
    return any(pattern.search(text) for pattern in _HALLUCINATIONS)


def collapse_repetitions(text: str) -> str:
    """« Je ne sais pas. Je ne sais pas. Je ne sais pas. Je ne sais pas. » → une seule fois."""
    # L'espace ajouté permet de reconnaître aussi la dernière répétition, en fin de texte
    return _REPEATED_PHRASE.sub(r"\1", text + " ").strip()


def clean_text(text: str) -> str:
    """Renvoie le texte nettoyé, ou une chaîne vide s'il ne reste rien d'utile."""
    if is_hallucination(text):
        return ""
    cleaned = collapse_repetitions(text)
    cleaned = _FILLERS.sub("", cleaned)
    cleaned = _SPACES.sub(" ", cleaned)
    cleaned = _LEADING_PUNCTUATION.sub("", cleaned).strip()
    if not cleaned:
        return ""
    # Majuscule en début de réplique si on a retiré une hésitation devant
    return cleaned[0].upper() + cleaned[1:]
