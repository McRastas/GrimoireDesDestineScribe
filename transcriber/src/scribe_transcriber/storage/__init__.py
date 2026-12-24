"""Tout ce qui touche au dossier ``data/``, partagé avec l'enregistreur.

Le paquet est découpé par sujet :

- ``layout``   : plan du dossier (noms des sous-dossiers et des fichiers) ;
- ``sessions`` : lire et écrire une session (``session.json``, audio, chronique) ;
- ``archives`` : conserver des sessions dans ``enregistrements/`` ;
- ``consents`` : choix des joueurs (``accords.json``) et leur application.

Le reste du programme importe depuis ``scribe_transcriber.storage``, sans savoir dans quel
fichier se trouve chaque fonction : c'est une « façade ». On peut ainsi réorganiser
l'intérieur du paquet sans toucher au code qui s'en sert. À l'intérieur du paquet, en
revanche, chaque fichier importe directement ses voisins (``from .layout import …``) :
passer par la façade créerait des imports circulaires.
"""

from .archives import ArchiveError, archive_session, audio_users_to_keep
from .consents import (
    ConsentFormatError,
    Consents,
    apply_latest_choices,
    load_consents,
    purge_refused_audio,
)
from .layout import (
    ARCHIVES_DIRNAME,
    AUDIO_DIRNAME,
    CONSENT_FILE,
    PUBLICATION_FILE,
    PUBLISHED_MARKER,
    RAW_TRANSCRIPT_FILE,
    SESSION_FILE,
    STORY_FILE,
    TRANSCRIPT_FILE,
    archives_root,
    audio_sessions,
    audio_user_dirs,
    find_session_dir,
    has_audio,
    sessions_root,
    trials_root,
)
from .sessions import (
    SessionFormatError,
    find_pending_sessions,
    list_segments,
    load_session,
    mark_published,
    publication_path,
    purge_audio,
    raw_transcript_path,
    story_path,
    transcript_path,
    update_session_file,
    write_json_atomic,
    write_raw_transcript,
    write_text_atomic,
    write_transcript,
)

# Liste explicite de ce que le paquet offre : c'est son « contrat » avec le reste du code
__all__ = [
    "ARCHIVES_DIRNAME",
    "AUDIO_DIRNAME",
    "CONSENT_FILE",
    "PUBLICATION_FILE",
    "PUBLISHED_MARKER",
    "RAW_TRANSCRIPT_FILE",
    "SESSION_FILE",
    "STORY_FILE",
    "TRANSCRIPT_FILE",
    "ArchiveError",
    "ConsentFormatError",
    "Consents",
    "SessionFormatError",
    "apply_latest_choices",
    "archive_session",
    "archives_root",
    "audio_sessions",
    "audio_user_dirs",
    "audio_users_to_keep",
    "find_pending_sessions",
    "find_session_dir",
    "has_audio",
    "list_segments",
    "load_consents",
    "load_session",
    "mark_published",
    "publication_path",
    "purge_audio",
    "purge_refused_audio",
    "raw_transcript_path",
    "sessions_root",
    "story_path",
    "transcript_path",
    "trials_root",
    "update_session_file",
    "write_json_atomic",
    "write_raw_transcript",
    "write_text_atomic",
    "write_transcript",
]
