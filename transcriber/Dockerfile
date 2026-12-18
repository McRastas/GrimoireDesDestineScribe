FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Les modèles Whisper sont téléchargés ici (volume persistant, voir docker-compose.yml)
    HF_HOME=/models

WORKDIR /app

# Dépendances d'abord : la couche reste en cache tant que pyproject.toml ne change pas
COPY pyproject.toml ./
COPY src ./src
RUN pip install .

# Utilisateur non privilégié (identifiant 1000, comme l'utilisateur par défaut de la Pi)
RUN useradd --uid 1000 --create-home scribe \
    && mkdir -p /models \
    && chown scribe:scribe /models
USER scribe

# Priorité basse : la transcription n'utilise le processeur que quand rien d'autre n'en a
# besoin (Foundry, Jellyfin, et surtout l'enregistrement d'une partie en cours).
# Une transcription longue peut ainsi déborder sur la journée sans rien ralentir.
ENTRYPOINT ["nice", "-n", "10", "python", "-m", "scribe_transcriber"]
