"""``python -m scribe_transcriber`` : lance le passage de nuit (voir ``commands/nightly.py``).

C'est ce que démarre l'image Docker. Ce fichier ne fait que passer la main : toute la
ligne de commande est dans ``commands/``, avec les autres commandes.
"""

from .commands.nightly import main

# Garde habituelle : rien ne se lance si un outil importe simplement ce fichier
if __name__ == "__main__":
    raise SystemExit(main())
