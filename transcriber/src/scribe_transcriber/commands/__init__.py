"""Les commandes qu'on tape : une par fichier, chacune avec sa fonction ``main``.

| Commande              | Fichier        | Rôle                                            |
|-----------------------|----------------|-------------------------------------------------|
| ``scribe-transcriber`` | ``nightly``    | passage de nuit : transcrire et publier          |
| ``scribe-archive``    | ``archive``    | conserver des sessions, ou les lister            |
| ``scribe-essai``      | ``trial``      | retranscrire une session sans rien publier       |
| ``scribe-glossary``   | ``glossary``   | voir ce que Whisper retient du glossaire         |
| ``scribe-benchmark``  | ``benchmark``  | comparer des modèles sur un texte lu             |
| ``scribe-vote``       | ``vote``       | voter entre les transcriptions de plusieurs modèles |

Les noms des commandes sont déclarés dans ``pyproject.toml`` (``[project.scripts]``) :
pip crée alors un petit programme pour chacune. Le nom à taper ne dépend donc pas de
l'emplacement du fichier, qu'on peut déplacer sans changer ses habitudes.

Règle de ce paquet : une commande lit les arguments, appelle le reste du programme et
affiche le résultat. Le travail lui-même est fait ailleurs (``pipeline``, ``storage``,
``bench``…), pour pouvoir être testé et réutilisé sans passer par la ligne de commande.
Aucun autre paquet n'importe ``commands`` : c'est la couche du dessus.
"""
