"""Synthèse vocale de la réponse du bot.

TtsHttp parle à un petit serveur TTS (OmniVoice ou autre, sur cet ordinateur ou un autre) : POST /tts {"text": …} -> audio/wav.
Le serveur lui-même est à installer avec OmniVoice (voir docs/IA_ET_VOIX.md) ; en attendant, VOIX_TTS=aucun
désactive la voix (la réponse part seulement dans le chat).
"""

import logging
import time
from typing import Protocol

import aiohttp

LOGGER = logging.getLogger("TTS")


class Tts(Protocol):
    nom: str

    async def dire(self, texte: str) -> tuple[bytes | None, float]: ...


class TtsAucun:
    nom = "aucun"

    async def dire(self, texte: str) -> tuple[bytes | None, float]:
        return None, 0.0


class TtsHttp:
    nom = "http"

    def __init__(self, url: str, voix: str = ""):
        self.url = url.rstrip("/")
        self.voix = voix

    async def dire(self, texte: str) -> tuple[bytes | None, float]:
        t = time.time()
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(f"{self.url}/tts", json={"text": texte, "voice": self.voix},
                                        timeout=aiohttp.ClientTimeout(total=30)) as r:
                    if r.status != 200:
                        LOGGER.error("TTS HTTP %s : %s", r.status, (await r.text())[:200])
                        return None, time.time() - t
                    return await r.read(), time.time() - t
        except Exception as exc:
            LOGGER.error("TTS injoignable : %s", exc)
            return None, time.time() - t


def creer_tts(kind: str, url: str, voix: str = "") -> Tts:
    return TtsHttp(url, voix) if kind == "http" and url else TtsAucun()
