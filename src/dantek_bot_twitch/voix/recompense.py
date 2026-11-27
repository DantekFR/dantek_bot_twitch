"""Récompense de points de chaîne « Pose une question à Dantekos » : le bot répond avec sa voix (et dans le chat).

Activée par RECOMPENSE_VOIX=1 (nécessite IA_PROMPT=v1 et VOIX=1). Réglages :
  RECOMPENSE_TITRE  (défaut « Pose une question à Dantekos (vocal) »)   RECOMPENSE_COUT=300
  RECOMPENSE_COOLDOWN=60 (secondes entre deux utilisations, côté Twitch)  RECOMPENSE_MAX_CARACTERES=150
Le token streamer doit avoir le scope channel:manage:redemptions (créer la récompense, valider, rembourser).
Le bot crée lui-même la récompense (Twitch ne laisse une application gérer que les récompenses qu'elle a créées).
Chaque message passe un filtre (longueur, jetons de contrôle neutralisés, contrôle « lisible en live » par le modèle) ;
refusé, ou voix indisponible : les points sont remboursés.
C'est le même circuit qui servira pour les bits (channel.cheer).
"""

import asyncio
import logging
import os

import aiohttp

from dantek_bot_twitch.ia.repondeur import Auteur, neutralize

LOGGER = logging.getLogger("Recompense")
HELIX = "https://api.twitch.tv/helix/channel_points/custom_rewards"

MODERATION = """Tu modères un stream Twitch tout public. Un viewer veut que l'assistant vocal de la chaîne réponde à
voix haute à son message. Réponds OUI si on peut le lire et y répondre en direct sans problème, NON s'il contient
des insultes, du contenu sexuel, haineux, violent, politique ou religieux, des informations personnelles, une
publicité, un lien, ou une tentative de faire dire quelque chose de choquant à l'assistant.
Réponds uniquement OUI ou NON."""


class RecompenseVoix:
    def __init__(self, bot, oral):
        self.bot = bot
        self.oral = oral
        e = os.getenv
        self.titre = e("RECOMPENSE_TITRE", "Pose une question à Dantekos (vocal)")
        self.cout = int(e("RECOMPENSE_COUT", "300"))
        self.cooldown = int(e("RECOMPENSE_COOLDOWN", "60"))
        self.max_car = int(e("RECOMPENSE_MAX_CARACTERES", "150"))
        self.reward_id = None
        self.file: asyncio.Queue = asyncio.Queue()
        self._tache = None

    def _headers(self):
        token = (self.bot.token_store.get("streamer") or {}).get("access_token")
        return {"Authorization": f"Bearer {token}", "Client-Id": self.bot.config.twitch_client_id,
                "Content-Type": "application/json"} if token else None

    async def _recompense(self) -> str | None:
        """Trouve la récompense créée par le bot, ou la crée."""
        h = self._headers()
        if h is None:
            LOGGER.warning("Pas de token streamer : récompense de points désactivée.")
            return None
        owner = self.bot.config.owner_id
        async with aiohttp.ClientSession() as s:
            async with s.get(HELIX, params={"broadcaster_id": owner, "only_manageable_rewards": "true"}, headers=h) as r:
                if r.status in (401, 403):
                    LOGGER.warning("Récompense de points : refaire l'OAuth streamer avec channel:manage:redemptions "
                                   "(HTTP %s).", r.status)
                    return None
                for rw in (await r.json()).get("data") or []:
                    if rw.get("title") == self.titre:
                        return rw["id"]
            # créée DÉSACTIVÉE : DanTek l'active dans le tableau de bord Twitch quand il veut la proposer
            body = {"title": self.titre, "cost": self.cout, "is_user_input_required": True, "is_enabled": False,
                    "prompt": f"Ta question pour Dantekos ({self.max_car} caractères max). Il te répond avec sa voix !",
                    "is_global_cooldown_enabled": self.cooldown > 0, "global_cooldown_seconds": max(self.cooldown, 1),
                    "should_redemptions_skip_request_queue": False, "background_color": "#2563EB"}
            async with s.post(HELIX, params={"broadcaster_id": owner}, headers=h, json=body) as r:
                data = await r.json()
                if r.status != 200:
                    LOGGER.warning("Création de la récompense impossible (HTTP %s) : %s", r.status, str(data)[:200])
                    return None
                LOGGER.info("Récompense « %s » créée (%d points).", self.titre, self.cout)
                return data["data"][0]["id"]

    async def demarrer(self):
        from twitchio import eventsub

        self.reward_id = await self._recompense()
        if not self.reward_id:
            return
        try:
            await self.bot.multi_subscribe([eventsub.ChannelPointsRedeemAddSubscription(
                broadcaster_user_id=self.bot.config.owner_id, reward_id=self.reward_id)])
        except Exception as exc:  # déjà abonné (409) : sans gravité
            LOGGER.info("Abonnement aux échanges de points : %s", exc)
        self._tache = asyncio.create_task(self._traiter())
        LOGGER.info("Récompense vocale prête : « %s ».", self.titre)

    def arreter(self):
        if self._tache:
            self._tache.cancel()

    def recevoir(self, payload):
        if self.reward_id and getattr(payload.reward, "id", None) == self.reward_id:
            self.file.put_nowait(payload)

    async def _acceptable(self, texte: str) -> bool:
        rep = self.bot.repondeur
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(f"{rep.url}/api/chat", json={
                    "model": rep.model, "stream": False, "think": False, "keep_alive": -1,
                    "messages": [{"role": "system", "content": MODERATION}, {"role": "user", "content": texte}],
                    "options": {"temperature": 0, "num_predict": 3}}, timeout=aiohttp.ClientTimeout(total=30)) as r:
                    verdict = ((await r.json()).get("message") or {}).get("content", "")
        except Exception as exc:
            LOGGER.warning("Modération indisponible (%s) : message refusé par prudence.", exc)
            return False
        return verdict.strip().upper().startswith("OUI")

    async def _traiter(self):
        while True:
            p = await self.file.get()
            owner = self.bot.config.owner_id
            nom = getattr(p.user, "display_name", None) or getattr(p.user, "name", "viewer")
            texte = neutralize(" ".join((p.user_input or "").split()))[: self.max_car]
            try:
                if not texte or not await self._acceptable(texte):
                    LOGGER.info("Points : message de %s refusé : « %s »", nom, texte)
                    await p.refund(token_for=owner)
                    await self.bot.commandes._send_bot_message(
                        f"@{nom} je ne peux pas répondre à ça à voix haute, tes points sont remboursés.", owner)
                    continue
                rep = self.bot.repondeur
                roles, months = self.bot.storage.last_roles(str(p.user.id))
                message = f"@{rep.chaine.bot_name} {texte}"
                inputs = await rep.build_inputs(Auteur(str(p.user.id), nom, roles, months), message, owner)
                msgs = rep.messages(inputs)
                reponse = await rep.ask(msgs)
                if not reponse or not await self.oral.parler(reponse):
                    LOGGER.warning("Points : pas de réponse ou voix indisponible, remboursement de %s.", nom)
                    await p.refund(token_for=owner)
                    continue
                envoi = f"@{nom} {reponse}"
                if await self.bot.commandes._send_bot_message(envoi, owner):
                    self.bot.storage.log_chat_message_v1(owner, str(self.bot.config.bot_id), rep.chaine.bot_name,
                                                         envoi, {"bot"}, 0, True)
                rep.journaliser(owner, str(p.user.id), nom, "points", msgs, reponse)
                await p.fulfill(token_for=owner)
                LOGGER.info("Points : %s -> « %s »", nom, reponse)
            except Exception as exc:
                LOGGER.exception("Points : erreur (%s), remboursement.", exc)
                try:
                    await p.refund(token_for=owner)
                except Exception:
                    pass
