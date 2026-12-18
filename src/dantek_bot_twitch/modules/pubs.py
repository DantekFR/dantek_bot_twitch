"""Pubs Twitch au bon moment (analyse du 30/11/2026 : pubs automatiques en plein code ; demande de DanTek le 06/12).

1. Quand OBS passe sur la scène de pause (PUB_SCENE, « PAUSE » par défaut), le bot lance lui-même la pub et le dit dans
   le chat. Le signal vient de la page d'overlay ouverte dans OBS (événement obsSceneChanged -> POST /overlay/scene,
   réservé aux machines de ADMIN_IPS). Seulement en live ; une seule fois par tranche de 8 min (limite de Twitch).
2. Pendant le live, le bot lit le planning des pubs de Twitch chaque minute ; quand une pub automatique arrive dans
   PUB_AVANCE secondes (300 par défaut), il prévient DanTek dans le chat pour qu'il parte en pause avant.

Twitch : POST /channels/commercial (scope channel:edit:commercial) et GET /channels/ads (channel:read:ads), avec le
jeton « streamer ». Sans ces scopes : avertissement dans le journal avec le lien de réautorisation.
18/12 : pendant une rafale de Cheer (overlay/rafale.py), une pub automatique qui arrive est repoussée de 5 min
(POST /channels/ads/schedule/snooze, scope channel:manage:ads ; Twitch donne quelques reports, rechargés chaque heure).
Réglages (.env) : PUBS=0 coupe tout ; PUB_SCENE=PAUSE ; PUB_AVANCE=300 ; PUB_DUREE=180 (secondes, 30 à 180 : 3 min,
choix de DanTek le 06/12 ; une pub de 3 min repousse le plus loin les pubs automatiques).
"""

import asyncio
import logging
import os
import time
from datetime import datetime

import aiohttp

LOGGER = logging.getLogger("Pubs")
HELIX = "https://api.twitch.tv/helix/channels"
SCOPES = ("channel:edit:commercial", "channel:read:ads", "channel:manage:ads")
REPOUSSER_AVANT = 120  # 18/12 : pub automatique dans moins de 2 min pendant une rafale de Cheer -> repoussée (snooze)
ECART_MIN = 480  # Twitch refuse une nouvelle pub moins de 8 min après la précédente


def actif() -> bool:
    return os.getenv("PUBS", "1") != "0"


def scene_pause() -> str:
    return os.getenv("PUB_SCENE", "PAUSE").strip().upper()


def instant(valeur) -> float | None:
    """next_ad_at / last_ad_at de Twitch (RFC 3339 ou secondes Unix) -> secondes Unix ; None si vide."""
    if valeur in (None, "", 0, "0"):
        return None
    s = str(valeur).strip()
    if s.isdigit():
        return float(s)
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def duree_pub(planning: dict | None = None) -> int:
    """Durée de la pub lancée à la pause : PUB_DUREE, 3 min par défaut (Twitch : 30 à 180 s)."""
    choix = os.getenv("PUB_DUREE", "180").strip()
    return max(30, min(180, int(choix) if choix.isdigit() else 180))


def texte_duree(s: int) -> str:
    m, r = divmod(int(s), 60)
    if not m:
        return f"{r} s"
    return f"{m} min" + (f" {r:02d}" if r else "")


def a_prevenir(planning: dict | None, maintenant: float, avance: int, deja: float | None) -> float | None:
    """Heure de la prochaine pub automatique s'il faut prévenir DanTek maintenant (une seule fois par pub), sinon None."""
    prochaine = instant((planning or {}).get("next_ad_at"))
    if prochaine is None or prochaine == deja:
        return None
    reste = prochaine - maintenant
    return prochaine if 0 < reste <= avance else None


class Pubs:
    def __init__(self, bot):
        self.bot = bot
        self.avance = int(os.getenv("PUB_AVANCE", "300"))
        self.derniere: float = 0.0          # dernière pub lancée par le bot (time.time())
        self.prevenu: float | None = None   # next_ad_at déjà annoncé
        self._scopes_signales = False
        self._tache: asyncio.Task | None = None
        self._taches: set[asyncio.Task] = set()

    # --- Twitch ---

    def _headers(self):
        token = (self.bot.token_store.get("streamer") or {}).get("access_token")
        return {"Authorization": f"Bearer {token}", "Client-Id": self.bot.config.twitch_client_id,
                "Content-Type": "application/json"} if token else None

    def _refus(self, quoi: str, status: int, data) -> None:
        if status in (401, 403) and not self._scopes_signales:
            from dantek_bot_twitch.modules import ban_partage
            LOGGER.warning("%s : HTTP %s. Il manque sans doute les autorisations %s au jeton streamer : ouvrir %s "
                           "connecté avec le compte de la chaîne.", quoi, status, ", ".join(SCOPES),
                           ban_partage.lien_autorisation())
            self._scopes_signales = True
        else:
            LOGGER.warning("%s : HTTP %s %s", quoi, status, str(data)[:200])

    async def planning(self) -> dict | None:
        h = self._headers()
        if h is None:
            return None
        async with aiohttp.ClientSession() as s:
            async with s.get(f"{HELIX}/ads", params={"broadcaster_id": self.bot.config.owner_id}, headers=h,
                             timeout=aiohttp.ClientTimeout(total=10)) as r:
                data = await r.json(content_type=None)
                if r.status != 200:
                    self._refus("Planning des pubs", r.status, data)
                    return None
                return (data.get("data") or [None])[0]

    async def lancer(self, duree: int) -> tuple[bool, str]:
        h = self._headers()
        if h is None:
            return False, "pas de jeton streamer"
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{HELIX}/commercial", headers=h, timeout=aiohttp.ClientTimeout(total=10),
                              json={"broadcaster_id": str(self.bot.config.owner_id), "length": duree}) as r:
                data = await r.json(content_type=None)
                if r.status != 200:
                    self._refus("Lancement de la pub", r.status, data)
                    return False, str(data.get("message") if isinstance(data, dict) else data)[:200]
                info = (data.get("data") or [{}])[0]
                return True, texte_duree(int(info.get("length") or duree))

    async def repousser(self) -> tuple[bool, str]:
        """Repousse la prochaine pub automatique de 5 min (snooze de Twitch)."""
        h = self._headers()
        if h is None:
            return False, "pas de jeton streamer"
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{HELIX}/ads/schedule/snooze", params={"broadcaster_id": self.bot.config.owner_id},
                              headers=h, timeout=aiohttp.ClientTimeout(total=10)) as r:
                data = await r.json(content_type=None)
                if r.status != 200:
                    self._refus("Report de la pub", r.status, data)
                    return False, str(data.get("message") if isinstance(data, dict) else data)[:200]
                info = (data.get("data") or [{}])[0]
                return True, f"reports restants : {info.get('snooze_count', '?')}"

    # --- comportement ---

    def rafale_en_cours(self) -> bool:
        """Un viewer enchaîne les Cheer en ce moment (overlay/rafale.py, via le module des commandes)."""
        rafale = getattr(getattr(self.bot, "commandes", None), "_rafale", None)
        return bool(rafale is not None and rafale.groupes)

    def en_live(self) -> bool:
        return getattr(getattr(self.bot, "live", None), "started_at", None) is not None

    async def _chat(self, texte: str) -> None:
        commandes = getattr(self.bot, "commandes", None)
        if commandes is not None:
            await commandes._send_bot_message(texte, str(self.bot.config.owner_id))

    def scene(self, nom: str) -> None:
        """Changement de scène signalé par l'overlay d'OBS (traité en tâche de fond)."""
        t = asyncio.create_task(self.traiter_scene(nom))
        self._taches.add(t)
        t.add_done_callback(self._taches.discard)

    async def traiter_scene(self, nom: str) -> str:
        if str(nom or "").strip().upper() != scene_pause():
            return "ignore"
        if not self.en_live():
            LOGGER.info("Scène %s hors live : pas de pub.", nom)
            return "hors_live"
        if time.time() - self.derniere < ECART_MIN:
            return "deja"
        self.derniere = time.time()  # tout de suite : plusieurs pages peuvent signaler le même changement
        try:
            duree = duree_pub(await self.planning())
            ok, info = await self.lancer(duree)
        except Exception as exc:
            ok, info = False, str(exc)
        if not ok:
            LOGGER.warning("Pub de la pause non lancée : %s", info)
            self.derniere = 0.0
            return "echec"
        LOGGER.info("Pub de la pause lancée (%s).", info)
        await self._chat(f"Petite pause : une pub de {info} se lance, merci de rester ! DanTek revient vite.")
        return "lancee"

    async def maintenant(self) -> tuple[bool, str]:
        """!pub ou « lance la pub » (Alt+C) : pub lancée tout de suite, sans passer par la scène de pause (09/12 : pub
        automatique tombée en plein code, « j'aurais pu lancer la pub le temps que je faisais mes trucs »).
        (True, "") : lancée, les viewers sont prévenus dans le chat ; (False, phrase) : ce qui bloque, pour DanTek."""
        if not self.en_live():
            return False, "Pas de live en cours : pas de pub."
        if time.time() - self.derniere < ECART_MIN:
            return False, "Une pub vient déjà d'être lancée : Twitch attend 8 minutes entre deux pubs."
        self.derniere = time.time()
        try:
            ok, info = await self.lancer(duree_pub(await self.planning()))
        except Exception as exc:
            ok, info = False, str(exc)
        if not ok:
            self.derniere = 0.0
            LOGGER.warning("Pub demandée non lancée : %s", info)
            return False, "Twitch a refusé la pub."
        LOGGER.info("Pub demandée lancée (%s).", info)
        await self._chat(f"Une pub de {info} se lance, merci de rester ! On se retrouve juste après.")
        return True, ""

    async def verifier(self) -> str | None:
        """Un tour de surveillance : prévient DanTek si une pub automatique approche."""
        if not self.en_live():
            return None
        planning = await self.planning()
        prochaine_pub = instant((planning or {}).get("next_ad_at"))
        if (prochaine_pub is not None and 0 < prochaine_pub - time.time() <= REPOUSSER_AVANT
                and self.rafale_en_cours()):
            ok, info = await self.repousser()
            LOGGER.info("Rafale de Cheer : pub automatique %s (%s).", "repoussée de 5 min" if ok else "PAS repoussée",
                        info)
            if ok:
                return "repoussee"
        prochaine = a_prevenir(planning, time.time(), self.avance, self.prevenu)
        if prochaine is None:
            return None
        self.prevenu = prochaine
        minutes = max(1, round((prochaine - time.time()) / 60))
        LOGGER.info("Pub automatique de Twitch dans %d min : DanTek prévenu.", minutes)
        await self._chat(f"DanTek : pub automatique de Twitch dans {minutes} min, c'est le moment de faire ta pause "
                         f"(scène {scene_pause().title()}).")
        return "prevenu"

    async def _boucle(self) -> None:
        await asyncio.sleep(20)
        while True:
            try:
                await self.verifier()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOGGER.debug("Surveillance des pubs : %s", exc)
            await asyncio.sleep(60)

    def demarrer(self) -> None:
        self._tache = asyncio.create_task(self._boucle())
        LOGGER.info("Pubs : lancées sur la scène %s, alerte %d min avant une pub automatique.", scene_pause(),
                    self.avance // 60)

    def arreter(self) -> None:
        for t in [self._tache, *self._taches]:
            if t is not None:
                t.cancel()
