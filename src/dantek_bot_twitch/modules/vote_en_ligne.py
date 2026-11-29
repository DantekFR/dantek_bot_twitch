"""Page de vote en ligne (Cloudflare) : le bot envoie les corrections de la semaine et récupère les votes.

Rien n'est ouvert chez DanTek : c'est le bot qui appelle la page, toutes les minutes. Les votes sont rangés dans
la même table que les votes du chat (identifiant Twitch du votant) : un viewer ne vote qu'une fois par correction.

Réglages (.env) :
  VOTE_URL=https://<la page>.workers.dev   (adresse donnée par !vote)
  VOTE_CLE=<secret partagé avec la page>   (CLE_BOT côté Cloudflare)
"""

import asyncio
import logging
import os

import aiohttp

LOGGER = logging.getLogger("VoteEnLigne")


class VoteEnLigne:
    def __init__(self, bot, url: str | None = None, cle: str | None = None, periode_s: float = 60):
        self.bot = bot
        self.url = (url if url is not None else os.getenv("VOTE_URL", "")).strip().rstrip("/")
        self.cle = cle if cle is not None else os.getenv("VOTE_CLE", "")
        self.periode_s = periode_s
        self.dernier_vote = 0  # numéro du dernier vote importé (au redémarrage : tout est relu, sans doublon)
        self._tache: asyncio.Task | None = None
        self.erreur = ""

    @property
    def actif(self) -> bool:
        return bool(self.url and self.cle)

    def demarrer(self) -> None:
        if self.actif:
            self._tache = asyncio.create_task(self._boucle())
            LOGGER.info("Page de vote en ligne : %s", self.url)

    def arreter(self) -> None:
        if self._tache:
            self._tache.cancel()

    async def _boucle(self) -> None:
        while True:
            try:
                await self.synchroniser()
                self.erreur = ""
            except Exception as exc:
                if str(exc) != self.erreur:  # une seule ligne par panne, pas toutes les minutes
                    LOGGER.warning("Page de vote injoignable : %s", exc)
                self.erreur = str(exc)
            await asyncio.sleep(self.periode_s)

    async def synchroniser(self) -> int:
        """Envoie les corrections de la semaine puis importe les nouveaux votes ; renvoie le nombre de votes importés."""
        from dantek_bot_twitch.overlay.serveur import debut_semaine

        storage = self.bot.storage
        semaine = debut_semaine()
        # viewer + message : l'échange qui a amené la réponse corrigée, pour que les votants puissent juger.
        # Modération : message du viewer supprimé -> ni son message ni son pseudo ; réponse ou correction
        # supprimée -> la correction n'est pas envoyée (la page remplace toute la liste de la semaine).
        corrections = [{"id": c["id"], "viewer": "" if c["masque"] else c["viewer"], "message": c["question"],
                        "reponse": c["answer"], "correction": c["correction"], "par": c["correction_by"],
                        "par_id": c.get("correction_by_id") or "", "corrige_le": c["corrected_at"]}
                       for c in storage.corrections_depuis(semaine, 500) if not c["retire"]]
        h = {"X-Cle": self.cle}
        nouveaux = 0
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
            async with s.post(f"{self.url}/api/bot/corrections", headers=h,
                              json={"semaine": semaine, "corrections": corrections}) as r:
                if r.status != 200:
                    raise RuntimeError(f"envoi des corrections : HTTP {r.status}")
            async with s.get(f"{self.url}/api/bot/votes", headers=h, params={"depuis": str(self.dernier_vote)}) as r:
                if r.status != 200:
                    raise RuntimeError(f"lecture des votes : HTTP {r.status}")
                votes = (await r.json()).get("votes") or []
        for v in votes:
            if storage.voter_correction(int(v["correction_id"]), str(v["votant_id"]), str(v["votant"])):
                nouveaux += 1
            self.dernier_vote = max(self.dernier_vote, int(v["id"]))
        if nouveaux:
            LOGGER.info("%d vote(s) reçu(s) de la page en ligne.", nouveaux)
            overlay = getattr(self.bot, "overlay", None)
            if overlay is not None:
                overlay.classement_change(evenement="vote_en_ligne")
        return nouveaux
