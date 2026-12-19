"""Lecture des fichiers audio et transcription en texte daté."""

import logging
import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import numpy as np

from .config import Settings
from .models import TimedText

if TYPE_CHECKING:  # import réservé au vérificateur de types : faster-whisper est lourd
    from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)

# Whisper travaille en 16 kHz mono : tous les tableaux audio du projet sont à ce format
SAMPLE_RATE = 16_000


# Phrase d'amorce toujours envoyée à Whisper. Le modèle imite le style de son « prompt
# initial » : une phrase bien ponctuée l'incite à ponctuer. Sans elle, large-v3-turbo
# écrit souvent tout en minuscules et sans points (constaté sur la Pi).
BASE_PROMPT = (
    "Bonjour à tous ! Ce soir, on reprend la partie de jeu de rôle là où on s'était arrêtés."
)


# faster-whisper ne garde que les 223 DERNIERS jetons du texte d'amorce (la moitié du
# contexte du décodeur, 448, moins un) : un texte plus long perd son début, phrase
# d'amorce comprise. On construit donc un texte qui tient dans cette limite.
PROMPT_MAX_TOKENS = 448 // 2 - 1


def unique_terms(glossary: Sequence[str]) -> list[str]:
    """Termes sans doublons (sans tenir compte des majuscules), dans l'ordre du fichier."""
    seen: set[str] = set()
    terms = []
    for term in (t.strip() for t in glossary):
        if term and term.casefold() not in seen:
            seen.add(term.casefold())
            terms.append(term)
    return terms


def _compose_prompt(terms: Sequence[str]) -> str:
    return f"{BASE_PROMPT} Noms utilisés : {', '.join(terms)}." if terms else BASE_PROMPT


def build_initial_prompt(
    glossary: Sequence[str], fits: Callable[[str], bool] = lambda _prompt: True
) -> tuple[str, list[str]]:
    """Phrase d'amorce suivie des PREMIERS termes du glossaire, tant que ``fits`` l'accepte.

    L'ordre du fichier fait donc office de priorité : les noms les plus fréquents en haut.
    Renvoie le texte d'amorce et les termes retenus.
    """
    used: list[str] = []
    for term in unique_terms(glossary):
        if not fits(_compose_prompt([*used, term])):
            break
        used.append(term)
    return _compose_prompt(used), used


@dataclass(frozen=True, slots=True)
class GlossaryReport:
    prompt: str
    tokens: int
    used: list[str]
    ignored: list[str]


def load_audio(path: Path) -> np.ndarray:
    """Décode un fichier (Ogg, m4a, mp3…) en tableau float32 mono à 16 kHz."""
    from faster_whisper import decode_audio

    return decode_audio(str(path), sampling_rate=SAMPLE_RATE)


class ModelLoadError(RuntimeError):
    """Le modèle n'a pas pu être chargé (réseau, disque, nom inconnu…).

    À ne jamais confondre avec un lot audio illisible : sans modèle, tout échouerait,
    et la session serait publiée vide puis son audio supprimé.
    """


class Transcriber(Protocol):
    """Tout objet qui a cette méthode convient : le vrai Whisper ou un faux dans les tests.

    Les temps renvoyés sont en secondes depuis le début du tableau audio.
    """

    def transcribe(self, audio: np.ndarray) -> list[TimedText]: ...


class WhisperTranscriber:
    """Transcription locale avec faster-whisper, sur processeur.

    Le modèle (plusieurs centaines de Mo) n'est chargé qu'au premier appel :
    si aucune session n'attend, le programme se termine en une seconde.
    """

    def __init__(
        self,
        *,
        model_name: str,
        compute_type: str,
        threads: int,
        language: str,
        beam_size: int = 5,
        glossary: Sequence[str] = (),
    ) -> None:
        self._model_name = model_name
        self._compute_type = compute_type
        self._threads = threads
        self._beam_size = beam_size
        self._language = language
        self._glossary = tuple(glossary)
        # Le texte d'amorce oriente Whisper vers la ponctuation et l'orthographe des noms.
        # Il est construit au chargement du modèle, dont le compteur de jetons fixe sa taille.
        self._initial_prompt = BASE_PROMPT
        self._glossary_report: GlossaryReport | None = None
        self._model: WhisperModel | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "WhisperTranscriber":
        return cls(
            model_name=settings.whisper_model,
            compute_type=settings.whisper_compute_type,
            threads=settings.whisper_threads,
            beam_size=settings.whisper_beam_size,
            language=settings.language,
            glossary=settings.glossary,
        )

    def _load_model(self) -> "WhisperModel":
        if self._model is None:
            from faster_whisper import WhisperModel

            logger.info(
                "Chargement du modèle Whisper %s (%s, %d cœurs, faisceau de %d)…",
                self._model_name,
                self._compute_type,
                self._threads,
                self._beam_size,
            )
            started = time.monotonic()
            try:
                self._model = WhisperModel(
                    self._model_name,
                    device="cpu",
                    compute_type=self._compute_type,
                    cpu_threads=self._threads,
                )
            except Exception as exc:
                hint = ""
                if os.environ.get("HF_HUB_OFFLINE") == "1":
                    hint = (
                        " (passage hors ligne : un modèle jamais téléchargé doit l'être d'abord,"
                        " voir le README, « Télécharger le modèle »)"
                    )
                raise ModelLoadError(
                    f"Impossible de charger le modèle Whisper {self._model_name!r} : {exc}{hint}"
                ) from exc
            logger.info("Modèle chargé en %.0f s", time.monotonic() - started)
            self._prepare_prompt()
        return self._model

    def _count_tokens(self, text: str) -> int:
        """Jetons du texte d'amorce, comptés comme faster-whisper le fera (espace initial)."""
        tokenizer = getattr(self._model, "hf_tokenizer", None)
        if tokenizer is None:  # version de faster-whisper inattendue : estimation prudente
            return len(text) // 2
        return len(tokenizer.encode(" " + text.strip(), add_special_tokens=False).ids)

    def _prepare_prompt(self) -> None:
        prompt, used = build_initial_prompt(
            self._glossary, fits=lambda text: self._count_tokens(text) <= PROMPT_MAX_TOKENS
        )
        terms = unique_terms(self._glossary)
        report = GlossaryReport(
            prompt=prompt,
            tokens=self._count_tokens(prompt),
            used=used,
            ignored=terms[len(used) :],
        )
        self._initial_prompt, self._glossary_report = prompt, report
        if report.ignored:
            logger.info(
                "Glossaire : %d termes sur %d utilisés (limite de Whisper : %d jetons). "
                "Ignorés à partir de « %s » : mettre les noms les plus fréquents en haut.",
                len(report.used),
                len(terms),
                PROMPT_MAX_TOKENS,
                report.ignored[0],
            )
        elif terms:
            logger.info("Glossaire : %d termes, tous utilisés.", len(terms))

    def glossary_report(self) -> GlossaryReport:
        """Ce que Whisper retiendra du glossaire (charge le modèle si besoin)."""
        self._load_model()
        assert self._glossary_report is not None
        return self._glossary_report

    def transcribe(self, audio: np.ndarray) -> list[TimedText]:
        model = self._load_model()
        segments, _info = model.transcribe(
            audio,
            language=self._language,
            initial_prompt=self._initial_prompt,
            # Nombre de phrases candidates explorées en parallèle. C'est le réglage qui pèse
            # le plus sur la vitesse sur processeur : 1 est 2 à 3 fois plus rapide que 5
            beam_size=self._beam_size,
            # Retire les blancs : plus rapide et limite les phrases inventées sur du silence
            vad_filter=True,
            # Ne pas réutiliser le texte précédent comme contexte : évite les boucles
            # de répétition, fréquentes sur de la parole découpée
            condition_on_previous_text=False,
            # Un seul essai par passage. Par défaut, Whisper recommence jusqu'à 5 fois un
            # passage qu'il juge douteux : mesuré sur la Pi, un lot de 45 s a ainsi pris
            # plus de 12 minutes. Les répétitions que ce repli évitait sont retirées
            # ensuite par text_cleanup.collapse_repetitions.
            temperature=0.0,
        )
        # « segments » est un générateur : la transcription a lieu pendant cette boucle,
        # phrase par phrase. Avec -v, chaque phrase s'affiche dès qu'elle est reconnue.
        duration = len(audio) / SAMPLE_RATE
        pieces: list[TimedText] = []
        for segment in segments:
            text = segment.text.strip()
            if not text:
                continue
            logger.debug("  %5.0f / %.0f s : %s", segment.end, duration, text)
            pieces.append(TimedText(start=segment.start, end=segment.end, text=text))
        return pieces
