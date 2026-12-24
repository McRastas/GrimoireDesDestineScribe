"""Transcripteur du Scribe : de l'audio des sessions à la chronique en Markdown.

Organisation du code, par fonctionnalité (un dossier par sujet) :

    scribe_transcriber/
    ├── __main__.py      python -m scribe_transcriber : lance le passage de nuit
    ├── config.py        réglages, lus dans les variables d'environnement
    ├── models.py        structures de données partagées (session, réplique…)
    ├── text.py          recollage des mots de Whisper (espaces, fragments comme « l' »)
    ├── pipeline.py      enchaînement complet : session → chronique publiée
    ├── storage/         dossier data/ : sessions, enregistrements conservés, accords
    ├── audio/           lecture des fichiers, volume, regroupement en lots
    ├── transcription/   Whisper, texte d'amorce, nettoyage du texte
    ├── chronicle/       ordre de la conversation, mise en page, publication
    ├── bench/           outils de mesure pour choisir un modèle
    └── commands/        les commandes qu'on tape (une par fichier)

Sens des dépendances, du haut vers le bas, jamais l'inverse :

    commands  →  pipeline, bench  →  storage, audio, transcription, chronicle
              →  models, text, config

Un paquet du bas ne connaît pas ceux du haut : ``storage`` ignore tout de Whisper, et
``chronicle`` ne sait pas d'où viennent les phrases. Chaque morceau se comprend et se
teste seul, et on peut en remplacer un (un autre modèle que Whisper, une publication
ailleurs que sur Discord) sans toucher aux autres.
"""

__version__ = "0.1.0"
