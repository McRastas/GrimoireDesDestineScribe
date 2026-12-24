"""Recollage des mots de Whisper en phrases.

faster-whisper rend chaque mot avec son espace de tête (« Bonjour », « la ») : recollés
tels quels, les mots redonnent la phrase. Deux cas demandent de l'attention.

1. Certains « mots » ne sont que des fragments. En français, « l'aventure » arrive en
   deux morceaux, « l » puis « 'aventure » ; de même « peut » et « -être », ou « viens »
   et « ? » (espace avant le point d'interrogation, à la française). Un fragment fait
   corps avec le mot qu'il complète : une intervention ne doit jamais couper entre eux.
2. Une phrase de Whisper commence parfois sans son espace de tête. Recollée à la
   précédente, « dans » + « Dans » donnait « dansDans » : l'espace est alors rétabli.

Utilisé par la transcription (``transcription/runner.py``) et par le découpage en
interventions (``chronicle/segmentation.py``).
"""

from collections.abc import Iterable

# Ponctuation ouvrante : elle fait corps avec le mot qui la suit (« « Bonjour »).
# Guillemets anglais ouvrants (\u201c, \u2018) écrits par leur code : à l'écran, ils se
# confondent avec leurs sosies ASCII.
_OPENING = frozenset("«\u201c\u2018([{¿¡")
# Après ces caractères, le mot suivant se colle sans espace : « l' » + « aventure »,
# « peut- » + « être », « ( » + « bis ». Apostrophe typographique (\u2019), trait
# d'union (\u2010) et trait d'union insécable (\u2011) inclus.
_NO_SPACE_AFTER = _OPENING | frozenset("'\u2019-\u2010\u2011/")


def opens(text: str) -> bool:
    """Ponctuation ouvrante seule (« « », « ( ») : elle va avec le mot suivant."""
    stripped = text.strip()
    return bool(stripped) and all(char in _OPENING for char in stripped)


def attaches_to_previous(text: str) -> bool:
    """Le mot complète-t-il le précédent ?

    Vrai pour un fragment collé, sans espace de tête et sans lettre au début
    (« 'aventure », « -être », « , »), et pour une ponctuation seule qui termine le mot
    précédent (« ? », « ! », « » »). Faux pour un mot ordinaire, même privé de son espace
    de tête (« Dans ») : il commence un nouveau mot, l'espace sera rétabli au recollage.
    """
    if not text:
        return False
    if not (text[0].isspace() or text[0].isalnum()):
        return True
    stripped = text.strip()
    return bool(stripped) and not any(char.isalnum() for char in stripped) and not opens(text)


def join_words(texts: Iterable[str]) -> str:
    """Recolle des mots de Whisper en une phrase, sans espace au début ni à la fin.

    Un mot qui commence par une lettre ou un chiffre sans espace de tête est le premier
    d'une phrase de Whisper : recollé à la précédente, il reçoit l'espace qui lui manque
    (« dans » + « Dans » → « dans Dans »). Les fragments restent collés (« l'aventure »).
    """
    parts: list[str] = []
    for text in texts:
        if not text:
            continue
        if parts and text[0].isalnum() and _needs_space_after(parts[-1]):
            parts.append(" ")
        parts.append(text)
    return "".join(parts).strip()


def _needs_space_after(text: str) -> bool:
    last = text[-1]
    return not (last.isspace() or last in _NO_SPACE_AFTER)
