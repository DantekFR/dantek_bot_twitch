"""Relance du chat muet en live gaming (analyse du 01/12/2026 au matin : aucun message pendant 105 min, aucune
question posée au chat ; demande de DanTek le 06/12).

En live, catégorie de jeu (pas dev), quand personne n'a écrit dans le chat depuis RELANCE_MINUTES (20 par défaut),
Dantekos pose une question au chat : message dans le chat et, si sa voix est branchée, à voix haute avec la fenêtre
de l'overlay. Le compte repart de zéro après chaque relance. Rien sur les scènes de pause et de fin (RELANCE_SCENES).
Réglages (.env) : RELANCE=0 coupe tout ; RELANCE_MINUTES=20 ; RELANCE_VOIX=0 pour le chat seulement ;
RELANCE_SCENES=PAUSE,FIN STREAM (scènes OBS sans relance, signalées par l'overlay).
"""

import asyncio
import logging
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

LOGGER = logging.getLogger("Relance")

QUESTIONS = (
    "Le chat est bien calme… Vous auriez fait quoi, vous, à la place de DanTek ?",
    "Petit sondage : qui a déjà joué à {jeu} ici ? Dites-le dans le chat !",
    "Votre pronostic : DanTek s'en sort, ou ça finit mal ? Répondez dans le chat.",
    "Une astuce pour DanTek sur {jeu} ? C'est le moment de la donner dans le chat.",
    # {moment} : « ce soir » ou « aujourd'hui » selon l'heure (10/12 : « ce soir » en plein live du matin ;
    # DanTek : « On n'est pas le soir. Il faut vraiment que je lui apprenne à bien parler »)
    "Note du chat : sur 10, il joue comment DanTek {moment} ?",
    "Vous êtes toujours là ? Dites bonjour dans le chat, DanTek vous lit !",
)


def actif() -> bool:
    return os.getenv("RELANCE", "1") != "0"


def scenes_exclues() -> set[str]:
    return {s.strip().upper() for s in os.getenv("RELANCE_SCENES", "PAUSE,FIN STREAM").split(",") if s.strip()}


def doit_relancer(maintenant: float, debut_live: float, dernier_chat: float, derniere_relance: float,
                  silence_s: float) -> bool:
    """Vrai si personne n'a écrit depuis silence_s (compté depuis le début du live, le dernier message ou la dernière
    relance, le plus récent des trois)."""
    return maintenant - max(debut_live, dernier_chat, derniere_relance) >= silence_s


def moment(heure: int | None = None) -> str:
    """« ce soir » à partir de 18 h (heure de Paris), « aujourd'hui » avant : les lives du matin vont de 10 h à 14 h 30."""
    if heure is None:
        heure = datetime.now(ZoneInfo("Europe/Paris")).hour
    return "ce soir" if heure >= 18 or heure < 5 else "aujourd'hui"


def question(i: int, jeu: str, heure: int | None = None) -> str:
    q = QUESTIONS[i % len(QUESTIONS)]
    if "{jeu}" in q and not jeu:
        return QUESTIONS[0]
    return q.format(jeu=jeu, moment=moment(heure))


class Relance:
    def __init__(self, bot):
        self.bot = bot
        self.silence_s = int(os.getenv("RELANCE_MINUTES", "20")) * 60
        self.voix = os.getenv("RELANCE_VOIX", "1") != "0"
        self.derniere = 0.0
        self.compte = int(time.time() // 3600)  # point de départ varié d'un live à l'autre
        self._tache: asyncio.Task | None = None

    def _debut_live(self) -> float | None:
        debut = getattr(getattr(self.bot, "live", None), "started_at", None)
        return debut.timestamp() if debut is not None else None

    def _gaming(self) -> bool:
        overlay = getattr(self.bot, "overlay", None)
        if overlay is not None:  # pas en Just Chatting : les questions parlent du jeu (09/12)
            neutre = getattr(overlay, "neutre", None)
            return overlay.univers() == "gaming" and not (neutre is not None and neutre())
        return True

    def _jeu(self) -> str:
        return (getattr(self.bot, "categorie_chaine", "") or getattr(getattr(self.bot, "live", None), "category", "")
                or "").strip()

    async def verifier(self, maintenant: float | None = None) -> str | None:
        maintenant = time.time() if maintenant is None else maintenant
        debut = self._debut_live()
        if debut is None or not self._gaming():
            return None
        if str(getattr(self.bot, "scene_obs", "") or "").strip().upper() in scenes_exclues():
            return None
        if not doit_relancer(maintenant, debut, getattr(self.bot, "dernier_chat", 0.0) or 0.0, self.derniere,
                             self.silence_s):
            return None
        self.derniere = maintenant
        texte = question(self.compte, self._jeu())
        self.compte += 1
        LOGGER.info("Chat muet depuis %d min : relance « %s »", self.silence_s // 60, texte)
        commandes = getattr(self.bot, "commandes", None)
        if commandes is not None:
            await commandes._send_bot_message(texte, str(self.bot.config.owner_id))
        oral = getattr(self.bot, "oral", None)
        if self.voix and oral is not None:
            try:
                if not await oral.parler(texte):
                    LOGGER.info("Relance : voix indisponible, chat seulement.")
            except Exception as exc:
                LOGGER.warning("Relance : erreur de voix (%s)", exc)
        return texte

    async def _boucle(self) -> None:
        await asyncio.sleep(30)
        while True:
            try:
                await self.verifier()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOGGER.warning("Relance du chat : %s", exc)
            await asyncio.sleep(30)

    def demarrer(self) -> None:
        self._tache = asyncio.create_task(self._boucle())
        LOGGER.info("Relance du chat : après %d min sans message, en live gaming.", self.silence_s // 60)

    def arreter(self) -> None:
        if self._tache is not None:
            self._tache.cancel()
