"""Synthèse vocale de la réponse du bot.

TtsHttp parle à un petit serveur TTS (OmniVoice, sur le portable ou le Deck) : POST /tts {"text": …} -> audio/wav.
Le serveur lui-même est à installer avec OmniVoice (voir docs/VOIX.md) ; en attendant, VOIX_TTS=aucun
désactive la voix (la réponse part seulement dans le chat).
"""

import logging
import os
import time
from typing import Callable, Protocol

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


CATEGORIES_DEV = "Software and Game Development,Science & Technology"
AGENT_VOIX = os.getenv("AGENT_VOIX_URL", "http://127.0.0.1:8180")


class TtsSelonLive:
    """Deux voix, choisies selon la catégorie du live (décision de DanTek, 30/11/2026) :
    live dev -> TTS_URL_DEV (OmniVoice sur la 4070 du PC, vrais rires) ; live jeu -> TTS_URL (Qwen3-TTS sur le Deck,
    la carte du PC reste au jeu). Si la voix choisie ne répond pas, l'autre prend le relais (jamais muet).
    VOIX_AUTO_PC=1 : le bot lance OmniVoice sur le PC (agent_voix.py) quand le live passe en dev et l'arrête au retour
    en jeu, seulement s'il l'avait lancé lui-même."""

    nom = "http auto (dev : PC, jeu : Deck)"

    def __init__(self, url_jeu: str, url_dev: str, voix: str, categorie: Callable[[], str]):
        self.jeu, self.dev = TtsHttp(url_jeu, voix), TtsHttp(url_dev, voix)
        self.categorie = categorie
        self.categories_dev = {c.strip().lower() for c in os.getenv(
            "VOIX_CATEGORIES_DEV", os.getenv("OVERLAY_CATEGORIES_DEV", CATEGORIES_DEV)).split(",") if c.strip()}
        self.auto_pc = os.getenv("VOIX_AUTO_PC", "0") == "1"
        self._univers: str | None = None
        self._pc_lance_par_bot = False

    def univers(self, categorie: str | None = None) -> str:
        cat = (self.categorie() if categorie is None else categorie) or ""
        return "dev" if cat.strip().lower() in self.categories_dev else "gaming"

    async def dire(self, texte: str) -> tuple[bytes | None, float]:
        dev = self.univers() == "dev"
        premiere, secours = (self.dev, self.jeu) if dev else (self.jeu, self.dev)
        audio, dt = await premiere.dire(texte)
        if audio is None:
            LOGGER.warning("Voix %s muette : la voix %s prend le relais", "du PC" if dev else "du Deck",
                           "du Deck" if dev else "du PC")
            audio, dt2 = await secours.dire(texte)
            dt += dt2
        return audio, dt

    async def suivre(self, categorie: str) -> None:
        """Appelé à chaque rafraîchissement de la catégorie : lance / arrête OmniVoice sur le PC si besoin.
        Catégorie neutre (Just Chatting) : la voix du moment est gardée (09/12 : le dev passé en Just Chatting
        coupait OmniVoice pour la voix du Deck)."""
        from dantek_bot_twitch.overlay.serveur import categories_neutres
        if (categorie or "").strip().lower() in categories_neutres() and self._univers is not None:
            return
        univers = self.univers(categorie)
        if univers == self._univers:
            return
        avant, self._univers = self._univers, univers
        LOGGER.info("Voix du bot : %s (%s)", "PC / OmniVoice" if univers == "dev" else "Deck / Qwen", categorie)
        if not self.auto_pc:
            return
        if univers == "dev":
            if await self._agent("lancer"):
                self._pc_lance_par_bot = True
        elif avant == "dev" and self._pc_lance_par_bot:
            if await self._agent("arreter"):
                self._pc_lance_par_bot = False

    async def _agent(self, action: str) -> bool:
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(f"{AGENT_VOIX}/{action}", timeout=aiohttp.ClientTimeout(total=10)) as r:
                    ok = r.status < 400
                    LOGGER.info("Voix du PC : %s -> HTTP %s", action, r.status)
                    return ok
        except Exception as exc:
            LOGGER.warning("Voix du PC : %s impossible (agent injoignable : %s)", action, exc)
            return False


def creer_tts(kind: str, url: str, voix: str = "", url_dev: str = "",
              categorie: Callable[[], str] | None = None) -> Tts:
    if kind != "http" or not url:
        return TtsAucun()
    if url_dev and categorie is not None:
        return TtsSelonLive(url, url_dev, voix, categorie)
    return TtsHttp(url, voix)
