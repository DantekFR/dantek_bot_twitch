"""Fumée au-dessus de la tête du streamer (idée de DanTek, 30/11/2026 ; « chauffer ma tête pour faire rire quand je
suis en réflexion profonde », 05/12).

La fumée est dessinée par overlay/fumee.html, une source OBS « FUMEE » posée sur la caméra : elle joue 10 s quand le
bot diffuse l'événement « fumee » et suit la tête (suivi_tete.py sur le PC d'OBS). Un seul déclencheur, voulu par
DanTek (06/12) : la récompense de points « Fais chauffer la tête de DanTek », créée DÉSACTIVÉE (à activer dans le
tableau de bord Twitch), sans texte à saisir ; remboursée si aucune source FUMEE n'est ouverte.
Essai sans points : /overlay/test?genre=fumee (machines de ADMIN_IPS).
Réglages (.env) : FUMEE=0 pour couper la récompense ; FUMEE_TITRE, FUMEE_COUT=500, FUMEE_COOLDOWN=120 (secondes).

18/12 (17/12 : fumée ratée, DanTek veut rembourser, « Consulter les demandes » vide) : l'échange n'est plus validé
tout de suite. Il reste « en attente » FUMEE_VALIDATION secondes (600 par défaut) : remboursable depuis le tableau de
bord Twitch, ou par !rembourse (streamer et modos : la dernière fumée en attente). Puis le bot le valide.
"""

import asyncio
import logging
import os
import time

import aiohttp

LOGGER = logging.getLogger("Fumee")
HELIX = "https://api.twitch.tv/helix/channel_points/custom_rewards"


def actif() -> bool:
    return os.getenv("FUMEE", "1") == "1"


def definition() -> dict:
    """Corps de création de la récompense (Helix)."""
    e = os.getenv
    cooldown = int(e("FUMEE_COOLDOWN", "120"))
    return {"title": e("FUMEE_TITRE", "Fais chauffer la tête de DanTek"), "cost": int(e("FUMEE_COUT", "500")),
            "prompt": "De la fumée sort de la tête de DanTek pendant quelques secondes.",
            "is_user_input_required": False, "is_enabled": False,
            "is_global_cooldown_enabled": cooldown > 0, "global_cooldown_seconds": max(cooldown, 1),
            "should_redemptions_skip_request_queue": False, "background_color": "#6B7280"}


class RecompenseFumee:
    def __init__(self, bot):
        self.bot = bot
        self.corps = definition()
        self.reward_id: str | None = None
        self._taches: set[asyncio.Task] = set()
        self.validation = int(os.getenv("FUMEE_VALIDATION", "600"))
        self.en_attente: list[tuple[float, str, object]] = []   # (heure, viewer, échange) pas encore validés

    def _headers(self):
        token = (self.bot.token_store.get("streamer") or {}).get("access_token")
        return {"Authorization": f"Bearer {token}", "Client-Id": self.bot.config.twitch_client_id,
                "Content-Type": "application/json"} if token else None

    async def _recompense(self) -> str | None:
        """Trouve la récompense du bot (par titre) ou la crée, désactivée."""
        h = self._headers()
        titre = self.corps["title"]
        if h is None:
            LOGGER.warning("Pas de token streamer : récompense « %s » indisponible.", titre)
            return None
        owner = self.bot.config.owner_id
        async with aiohttp.ClientSession() as s:
            async with s.get(HELIX, params={"broadcaster_id": owner, "only_manageable_rewards": "true"}, headers=h) as r:
                if r.status != 200:
                    LOGGER.warning("Récompenses de points : HTTP %s (scope channel:manage:redemptions ?)", r.status)
                    return None
                for rw in (await r.json()).get("data") or []:
                    if rw.get("title") == titre:
                        return rw["id"]
            async with s.post(HELIX, params={"broadcaster_id": owner}, headers=h, json=self.corps) as r:
                data = await r.json()
                if r.status != 200:
                    LOGGER.warning("Création de « %s » impossible (HTTP %s) : %s", titre, r.status, str(data)[:200])
                    return None
                LOGGER.info("Récompense « %s » créée, désactivée (%d points).", titre, self.corps["cost"])
                return data["data"][0]["id"]

    async def demarrer(self):
        from twitchio import eventsub

        self.reward_id = await self._recompense()
        if self.reward_id:
            try:
                await self.bot.multi_subscribe([eventsub.ChannelPointsRedeemAddSubscription(
                    broadcaster_user_id=self.bot.config.owner_id)])
            except Exception as exc:  # déjà abonné (409) : sans gravité
                LOGGER.debug("Abonnement aux échanges de points : %s", exc)
        LOGGER.info("Fumée prête : récompense %s.", "trouvée" if self.reward_id else "absente")

    def arreter(self):
        for t in list(self._taches):
            t.cancel()

    def recevoir(self, payload) -> bool:
        """Échange de points : traité ici si c'est notre récompense."""
        if not self.reward_id or getattr(payload.reward, "id", None) != self.reward_id:
            return False
        t = asyncio.create_task(self.traiter(payload))
        self._taches.add(t)
        t.add_done_callback(self._taches.discard)
        return True

    async def traiter(self, p) -> None:
        owner = self.bot.config.owner_id
        nom = getattr(p.user, "display_name", None) or getattr(p.user, "name", "viewer")
        overlay = getattr(self.bot, "overlay", None)
        try:
            if overlay is None or not overlay.pages_fumee:
                LOGGER.warning("Fumée de %s : aucune source FUMEE ouverte, points remboursés.", nom)
                await p.refund(token_for=owner)
                return
            overlay.fumee(nom)
            LOGGER.info("Fumée déclenchée par %s (points), validée dans %d s sauf remboursement.", nom,
                        self.validation)
        except Exception as exc:
            LOGGER.warning("Fumée de %s : %s", nom, exc)
            return
        entree = (time.monotonic(), nom, p)
        self.en_attente.append(entree)
        await asyncio.sleep(self.validation)
        if entree in self.en_attente:   # pas remboursée entre-temps
            self.en_attente.remove(entree)
            try:
                await p.fulfill(token_for=owner)
            except Exception as exc:   # déjà remboursée depuis le tableau de bord Twitch : sans gravité
                LOGGER.info("Fumée de %s : validation impossible (%s).", nom, exc)

    async def rembourser_derniere(self) -> str:
        """!rembourse : rend les points de la dernière fumée encore en attente. Phrase pour le chat."""
        if not self.en_attente:
            return "Aucune fumée à rembourser (après 10 minutes, l'échange est validé)."
        _, nom, p = self.en_attente.pop()
        try:
            await p.refund(token_for=self.bot.config.owner_id)
        except Exception as exc:
            LOGGER.warning("Remboursement de la fumée de %s : %s", nom, exc)
            return f"Je n'ai pas pu rembourser {nom} : déjà remboursé ou validé sur Twitch ?"
        LOGGER.info("Fumée de %s remboursée (!rembourse).", nom)
        return f"@{nom} fumée ratée, tes points sont remboursés."
