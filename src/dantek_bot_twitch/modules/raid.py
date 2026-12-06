"""Commande !raid : les chaînes que DanTek suit et qui sont en live, pour choisir chez qui envoyer le chat en fin de
live (02/12 : « j'ai personne, je ne sais pas qui vous emmener » ; 03/12 : « chez qui vous envoyer ?… pas le temps »).
Demande de DanTek le 06/12. Réservée au streamer et aux modos ; le bot propose, il ne lance pas le raid.

Twitch : GET /streams/followed (scope user:read:follows du jeton « streamer »). Les chaînes du même univers que le live
(dev ou gaming) d'abord, puis les autres ; RAID_MAX=5 chaînes au plus.
"""

import logging
import os

import aiohttp

LOGGER = logging.getLogger("Raid")
HELIX = "https://api.twitch.tv/helix/streams/followed"
SCOPES = ("user:read:follows",)
# pas de jeton streamer, ou droit manquant : à la voix (Alt+C), c'est dit à DanTek au lieu d'être écrit dans le chat
ERREUR_LECTURE = "Je ne peux pas lire les chaînes suivies pour l'instant (autorisation Twitch à refaire)."


def univers(categorie: str, categories_dev: set[str]) -> str:
    return "dev" if (categorie or "").strip().lower() in categories_dev else "gaming"


def propositions(streams: list[dict], mon_univers: str, categories_dev: set[str], maxi: int) -> list[dict]:
    """Même univers d'abord, puis par nombre de viewers (le plus grand d'abord)."""
    return sorted(streams, key=lambda s: (univers(s.get("game_name", ""), categories_dev) != mon_univers,
                                          -int(s.get("viewer_count") or 0)))[:maxi]


def texte(streams: list[dict]) -> str:
    if not streams:
        return "Aucune chaîne suivie n'est en live en ce moment."
    parties = []
    for s in streams:
        jeu = (s.get("game_name") or "").strip()
        n = int(s.get("viewer_count") or 0)
        details = ", ".join(x for x in (jeu, f"{n} viewer{'s' if n > 1 else ''}") if x)
        parties.append(f"{s.get('user_name') or s.get('user_login')} ({details})")
    return ("En live parmi les chaînes suivies : " + " · ".join(parties))[:450]


async def en_live(bot) -> list[dict] | None:
    """Chaînes suivies en live (None : pas de jeton ou droit manquant, détail dans le journal)."""
    token = (bot.token_store.get("streamer") or {}).get("access_token")
    if not token:
        return None
    h = {"Authorization": f"Bearer {token}", "Client-Id": bot.config.twitch_client_id}
    async with aiohttp.ClientSession() as s:
        async with s.get(HELIX, params={"user_id": str(bot.config.owner_id), "first": "100"}, headers=h,
                         timeout=aiohttp.ClientTimeout(total=10)) as r:
            data = await r.json(content_type=None)
            if r.status != 200:
                from dantek_bot_twitch.modules import ban_partage
                LOGGER.warning("!raid : HTTP %s %s. Il manque sans doute l'autorisation user:read:follows au jeton "
                               "streamer : ouvrir %s connecté avec le compte de la chaîne.", r.status,
                               str(data)[:150], ban_partage.lien_autorisation())
                return None
            return [x for x in data.get("data") or [] if str(x.get("user_id")) != str(bot.config.owner_id)]


async def reponse(bot) -> str:
    streams = await en_live(bot)
    if streams is None:
        return ERREUR_LECTURE
    overlay = getattr(bot, "overlay", None)
    if overlay is not None:
        dev, mon_univers = overlay.categories_dev, overlay.univers()
    else:
        from dantek_bot_twitch.overlay.serveur import CATEGORIES_DEV
        dev = {c.strip().lower() for c in os.getenv("OVERLAY_CATEGORIES_DEV", CATEGORIES_DEV).split(",") if c.strip()}
        mon_univers = univers(getattr(bot, "categorie_chaine", "") or "", dev)
    return texte(propositions(streams, mon_univers, dev, int(os.getenv("RAID_MAX", "5"))))
