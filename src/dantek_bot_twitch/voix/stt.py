"""Transcription de la voix du streamer : Whisper (whisper.cpp sur le Deck) ou Gemma 4 (audio natif, Ollama).

Les deux renvoient (texte, secondes). Choix par VOIX_STT=whisper|gemma dans .env (comparés au duel du live).
"""

import base64
import logging
import time
from typing import Protocol

import aiohttp

LOGGER = logging.getLogger("STT")


class Stt(Protocol):
    nom: str

    async def transcrire(self, wav: bytes, vocabulaire: str = "") -> tuple[str, float]: ...


# Vocabulaire de la chaîne donné à la transcription (19/12 : « Restrover », « Goldita », « tecosse » : des noms
# propres déformés). Whisper le reçoit comme « prompt » (texte qui précède l'audio : il en reprend l'orthographe),
# Gemma dans sa consigne. Court : Whisper ne garde que ~220 tokens de prompt.
VOCABULAIRE_MAX = 600  # caractères


class SttWhisper:
    """whisper-server (whisper.cpp) : POST /inference, multipart, réponse JSON {"text": …}."""

    nom = "whisper"

    def __init__(self, url: str, langue: str = "fr"):
        self.url = url.rstrip("/")
        self.langue = langue

    async def transcrire(self, wav: bytes, vocabulaire: str = "") -> tuple[str, float]:
        t = time.time()
        form = aiohttp.FormData()
        if vocabulaire:
            form.add_field("prompt", vocabulaire[:VOCABULAIRE_MAX])
        form.add_field("file", wav, filename="prise.wav", content_type="audio/wav")
        form.add_field("response_format", "json")
        form.add_field("temperature", "0")
        form.add_field("language", self.langue)
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.url}/inference", data=form, timeout=aiohttp.ClientTimeout(total=30)) as r:
                r.raise_for_status()
                data = await r.json(content_type=None)
        return " ".join(str(data.get("text", "")).split()), time.time() - t


class SttGemma:
    """Gemma 4 E4B (Ollama) : l'audio passe dans le champ « images » de /api/chat (WAV 16 kHz mono en base64)."""

    nom = "gemma"
    CONSIGNE = "Transcris exactement ce que dit cette personne, en français, sans rien ajouter."

    def __init__(self, url: str, model: str):
        self.url = url.rstrip("/")
        self.model = model

    async def transcrire(self, wav: bytes, vocabulaire: str = "") -> tuple[str, float]:
        t = time.time()
        consigne = self.CONSIGNE
        if vocabulaire:
            consigne += f" Noms propres possibles : {vocabulaire[:VOCABULAIRE_MAX]}"
        payload = {"model": self.model, "stream": False, "think": False, "keep_alive": -1,
                   "options": {"temperature": 0, "num_predict": 120},
                   "messages": [{"role": "user", "content": consigne,
                                 "images": [base64.b64encode(wav).decode()]}]}
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.url}/api/chat", json=payload, timeout=aiohttp.ClientTimeout(total=30)) as r:
                r.raise_for_status()
                data = await r.json()
        return " ".join(((data.get("message") or {}).get("content") or "").split()), time.time() - t


def creer_stt(kind: str, whisper_url: str, ollama_url: str, gemma_model: str) -> Stt:
    if kind == "gemma":
        return SttGemma(ollama_url, gemma_model)
    return SttWhisper(whisper_url)
