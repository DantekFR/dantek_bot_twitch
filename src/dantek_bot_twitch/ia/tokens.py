"""Compteur de tokens pour les plafonds du prompt v1 (tokenizer de Ministral 3, comme à l'entraînement).

Le fichier tokenizer.json (~17 Mo) est téléchargé une fois depuis Hugging Face dans le dossier data/,
puis lu localement. Sans lui, on retombe sur une estimation prudente (on surestime pour ne jamais
dépasser le contexte du modèle).
"""

import logging
import urllib.request
from collections.abc import Callable
from pathlib import Path

LOGGER = logging.getLogger("Tokens")

# Même fichier que celui de l'entraînement (empreinte vérifiée : identique au tokenizer de l'adaptateur v0)
TOKENIZER_URL = "https://huggingface.co/unsloth/Ministral-3-3B-Instruct-2512/resolve/main/tokenizer.json"
TOKENIZER_FILE = "tokenizer_ministral3.json"


def estimate_tokens(text: str) -> int:
    """Estimation sans tokenizer : ~3 caractères par token en français (volontairement pessimiste)."""
    return len(text) // 3 + 1


def load_counter(data_dir: Path, download: bool = True) -> tuple[Callable[[str], int], bool]:
    """Renvoie (compteur, exact). exact = False si on utilise l'estimation."""
    path = Path(data_dir) / TOKENIZER_FILE
    if not path.exists() and download:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            urllib.request.urlretrieve(TOKENIZER_URL, tmp)
            tmp.replace(path)
            LOGGER.info("Tokenizer de Ministral 3 téléchargé : %s", path)
        except Exception as exc:  # réseau coupé, HF indisponible…
            LOGGER.warning("Téléchargement du tokenizer impossible (%s) : estimation utilisée.", exc)
    if path.exists():
        try:
            from tokenizers import Tokenizer

            tok = Tokenizer.from_file(str(path))
            return (lambda text: len(tok.encode(text, add_special_tokens=False).ids)), True
        except Exception as exc:
            LOGGER.warning("Tokenizer illisible (%s) : estimation utilisée.", exc)
    return estimate_tokens, False
