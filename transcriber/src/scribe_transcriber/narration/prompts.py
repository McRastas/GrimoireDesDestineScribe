"""Consignes données au modèle de langage, en français.

Elles sont écrites pour des modèles locaux de taille modeste : règles courtes, format de
réponse imposé rubrique par rubrique, exemples de cas vides (« (aucun) »). La consigne
générale (SYSTEM) vaut pour toutes les demandes.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

SYSTEM = """\
Tu es le scribe d'une partie de jeu de rôle sur table, jouée en vocal sur Discord.
On te confie la transcription automatique d'un passage : chaque ligne donne l'heure, la
personne qui parle et ce qu'elle a dit. La reconnaissance vocale fait des erreurs,
surtout sur les noms propres : corrige-les d'après le contexte et les noms connus.

Règles :
- N'invente rien. N'écris que ce que la transcription permet d'affirmer ; dans le doute,
  laisse de côté.
- Le meneur décrit les scènes et fait parler les personnages non joueurs. Les joueurs
  parlent pour leur personnage, ou entre eux, hors du jeu.
- Sépare le jeu (ce qui arrive aux personnages dans l'histoire) du hors-jeu (règles, jets
  de dés, organisation, discussions sans rapport avec la partie).
- Désigne les personnages par leur nom dans l'histoire, pas par le pseudo du joueur.
- Écris en français, au passé, à la troisième personne, dans un style de récit sobre."""

ANSWER_FORMAT = """\
Réponds exactement dans ce format, sans rien avant ni après :
TITRE : titre court de la scène, huit mots au plus
RÉCIT :
ce qui arrive dans le jeu, en un ou plusieurs paragraphes ; « (aucun) » s'il ne se passe
rien dans le jeu
RÉPLIQUES :
- « réplique marquante, recopiée mot pour mot » — nom du personnage
(trois au plus ; « (aucune) » sinon)
À RETENIR :
- personnage non joueur rencontré, lieu, objet, indice, décision ou piste ouverte
(« (rien) » sinon)
HORS-JEU :
- seulement l'organisation : prochaine partie, règle décidée, absence prévue
(« (rien) » sinon ; jamais de discussion personnelle)"""

RETRY_REMINDER = (
    "\n\nAttention : ta réponse précédente ne respectait pas le format. Réponds uniquement "
    "avec les rubriques TITRE, RÉCIT, RÉPLIQUES, À RETENIR et HORS-JEU."
)

# Ce qui précède le passage, repris du récit déjà écrit : la suite reste cohérente
PREVIOUS_CHARS = 600
# Titre de la scène précédente, rappelé pour qu'une scène qui continue garde son titre
PREVIOUS_TITLE_CHARS = 200
# Les noms connus donnés au modèle : de quoi corriger l'orthographe, sans noyer le passage
MAX_GLOSSARY_CHARS = 1200


def context(campaign: str, glossary: tuple[str, ...]) -> str:
    """Contexte commun à toutes les demandes : la campagne, les noms connus."""
    names = ", ".join(glossary)
    if len(names) > MAX_GLOSSARY_CHARS:
        names = names[:MAX_GLOSSARY_CHARS].rsplit(", ", 1)[0]
    return (
        "Contexte de la campagne, écrit par le meneur :\n"
        f"{campaign.strip() or '(aucun)'}\n\n"
        f"Noms propres connus : {names or '(aucun)'}"
    )


def block_prompt(
    shared: str,
    previous: str,
    previous_title: str,
    start: datetime,
    end: datetime,
    transcript: str,
    tz: ZoneInfo,
) -> str:
    """Demande pour un passage : son récit, ses répliques, ce qu'il faut retenir."""
    before = previous[-PREVIOUS_CHARS:].strip() if previous else "(début de la partie)"
    same_scene = (
        f"La scène précédente s'intitulait « {previous_title} » : si ce passage la "
        "continue, reprends exactement ce titre.\n\n"
        if previous_title
        else ""
    )
    return (
        f"{shared}\n\n"
        f"Ce qui s'est passé juste avant : {before}\n\n"
        f"{same_scene}"
        f"Passage de {start.astimezone(tz):%H:%M} à {end.astimezone(tz):%H:%M} :\n"
        f"{transcript}\n\n"
        f"{ANSWER_FORMAT}"
    )


def summary_prompt(texts: list[str], sentences: int) -> str:
    """Demande de résumé de passages successifs (pour « En bref »)."""
    joined = "\n\n".join(texts)
    return (
        "Voici, dans l'ordre, le récit de passages successifs d'une partie de jeu de rôle :\n\n"
        f"{joined}\n\n"
        f"Résume-les en {sentences} phrases au plus, au passé, sans rien ajouter qui n'y "
        "figure pas. Réponds seulement par le résumé."
    )


# Taille fixe d'une demande de passage, hors contexte, passage précédent et transcription
FIXED_BLOCK_CHARS = (
    len(SYSTEM) + len(ANSWER_FORMAT) + len(RETRY_REMINDER) + PREVIOUS_TITLE_CHARS + 200
)
FIXED_SUMMARY_CHARS = len(SYSTEM) + len(summary_prompt([], 5))
