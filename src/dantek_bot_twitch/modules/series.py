"""Séries de visionnage partagées dans le chat (live du 01/12/2026 au soir : une série partagée est passée inaperçue
pendant 1 h 30 ; choix de DanTek le 06/12 : pas d'alerte à l'écran, Dantekos le dit à voix haute puis lit le message
que le viewer a écrit en partageant sa série).

Twitch : notification du chat de type « watch_streak » (channel.chat.notification, déjà suivie par le bot).
Voix absente : merci écrit dans le chat à la place. Plusieurs séries d'un coup : lues l'une après l'autre.
Essai : /overlay/test?genre=serie&nom=Moustik&nombre=15&texte=... (voix seulement).
Réglages (.env) : SERIES=0 coupe tout ; SERIES_MAX_CARACTERES=200 (longueur lue du message du viewer).
"""

import asyncio
import logging
import os

LOGGER = logging.getLogger("Series")


def actif() -> bool:
    return os.getenv("SERIES", "1") != "0"


def depuis_notification(p) -> tuple[str, int, str] | None:
    """Notification du chat -> (nom, nombre de lives d'affilée, message du viewer), ou None si ce n'est pas une série."""
    if (getattr(p, "notice_type", "") or "") != "watch_streak" or getattr(p, "watch_streak", None) is None:
        return None
    user = getattr(p, "chatter", None)
    nom = getattr(user, "display_name", None) or getattr(user, "name", None) or "Quelqu'un"
    maxi = int(os.getenv("SERIES_MAX_CARACTERES", "200"))
    texte = " ".join(str(getattr(p, "text", "") or "").split())[:maxi]
    return nom, int(p.watch_streak.streak), texte


def phrase(nom: str, serie: int, texte: str) -> str:
    merci = f"Merci {nom} pour ta série de {serie} lives d'affilée !"
    return f"{merci} {nom} dit : {texte}" if texte else merci


class Series:
    def __init__(self, bot):
        self.bot = bot
        self._verrou = asyncio.Lock()
        self._taches: set[asyncio.Task] = set()

    def recevoir(self, payload) -> bool:
        try:
            s = depuis_notification(payload)
        except Exception as exc:
            LOGGER.warning("Série de visionnage illisible : %s", exc)
            return False
        if s is None:
            return False
        t = asyncio.create_task(self.traiter(*s))
        self._taches.add(t)
        t.add_done_callback(self._taches.discard)
        return True

    async def traiter(self, nom: str, serie: int, texte: str, essai: bool = False) -> str:
        """essai : /overlay/test?genre=serie (voix seulement, jamais de message dans le chat)."""
        async with self._verrou:  # une série après l'autre : les voix ne se chevauchent pas
            LOGGER.info("Série de visionnage : %s, %d lives d'affilée, « %s »", nom, serie, texte)
            oral = getattr(self.bot, "oral", None)
            if oral is not None:
                try:
                    if await oral.parler(phrase(nom, serie, texte), affiche=texte or phrase(nom, serie, ""),
                                         mode="lire", auteur=nom):
                        return "voix"
                except Exception as exc:
                    LOGGER.warning("Série de %s : erreur de voix (%s)", nom, exc)
            commandes = getattr(self.bot, "commandes", None)
            if essai:
                return "sans_voix"
            if commandes is not None:
                await commandes._send_bot_message(f"Merci @{nom} pour ta série de {serie} lives d'affilée !",
                                                  str(self.bot.config.owner_id))
            return "chat"

    def arreter(self) -> None:
        for t in list(self._taches):
            t.cancel()
