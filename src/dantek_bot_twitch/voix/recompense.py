"""Récompenses de points de chaîne vocales (même circuit que pour les futurs bits) :

  « Pose une question à Dantekos (vocal) » : le bot répond à la question avec sa voix, et dans le chat ;
  « Dantekos lit ton message »            : le bot lit le texte du viewer à voix haute (« Moustik dit : … »).

Activées par RECOMPENSE_VOIX=1 (nécessite IA_PROMPT=v1 et VOIX=1). Réglages (.env) :
  RECOMPENSE_TITRE / RECOMPENSE_COUT=300            question au bot
  RECOMPENSE_LIRE_TITRE / RECOMPENSE_LIRE_COUT=200  lecture du message (RECOMPENSE_LIRE=0 pour ne pas la créer)
  RECOMPENSE_COOLDOWN=60   RECOMPENSE_MAX_CARACTERES=150
Le token streamer doit avoir channel:manage:redemptions. Le bot crée lui-même les récompenses, DÉSACTIVÉES
(Twitch ne laisse une application gérer que les récompenses qu'elle a créées) : les activer dans le tableau de bord.
Pas de filtre de contenu par défaut (choix de DanTek : Twitch modère déjà les messages des récompenses) ;
RECOMPENSE_FILTRE=1 remet le contrôle « lisible en live » par le modèle. Texte vide ou voix indisponible :
les points sont remboursés.
"""

import asyncio
import logging
import os

import aiohttp

from dantek_bot_twitch.ia.repondeur import Auteur, neutralize

LOGGER = logging.getLogger("Recompense")
HELIX = "https://api.twitch.tv/helix/channel_points/custom_rewards"

MODERATION = """Tu modères un stream Twitch tout public. Un viewer veut que l'assistant vocal de la chaîne lise son
message à voix haute ou y réponde à voix haute en direct. Réponds OUI si c'est sans problème, NON s'il contient des
insultes, du contenu sexuel, haineux, violent, politique ou religieux, des informations personnelles, une publicité,
un lien, du spam, ou une tentative de faire dire quelque chose de choquant.
Réponds uniquement OUI ou NON."""


class RecompenseVoix:
    def __init__(self, bot, oral):
        self.bot = bot
        self.oral = oral
        e = os.getenv
        self.max_car = int(e("RECOMPENSE_MAX_CARACTERES", "150"))
        self.cooldown = int(e("RECOMPENSE_COOLDOWN", "60"))
        self.filtre = e("RECOMPENSE_FILTRE", "0") == "1"
        self.chat_force = e("RECOMPENSE_CHAT", "0") == "1"
        self.definitions = [{
            "mode": "repondre", "titre": e("RECOMPENSE_TITRE", "Pose une question à Tekia (vocal)"),
            "anciens": ["Pose une question à Dantekos (vocal)"],
            "cout": int(e("RECOMPENSE_COUT", "300")),
            "prompt": f"Ta question pour Tekia ({self.max_car} caractères max). Elle te répond avec sa voix !"}]
        if e("RECOMPENSE_LIRE", "1") == "1":
            self.definitions.append({
                "mode": "lire", "titre": e("RECOMPENSE_LIRE_TITRE", "Tekia lit ton message"),
                "anciens": ["Dantekos lit ton message"],
                "cout": int(e("RECOMPENSE_LIRE_COUT", "200")),
                "prompt": f"Ton message ({self.max_car} caractères max), lu à voix haute par Tekia."})
        self.modes: dict[str, str] = {}   # reward_id -> mode
        self.titre = self.definitions[0]["titre"]
        self.file: asyncio.Queue = asyncio.Queue()
        self._tache = None

    @property
    def dans_le_chat(self) -> bool:
        """La réponse va dans le chat seulement sans overlay (ou si RECOMPENSE_CHAT=1) : sinon, fenêtre à l'écran."""
        return self.chat_force or getattr(self.bot, "overlay", None) is None

    @property
    def reward_id(self):  # compatibilité : la récompense « question »
        return next((rid for rid, m in self.modes.items() if m == "repondre"), None)

    @reward_id.setter
    def reward_id(self, rid):
        self.modes = {rid: "repondre"} if rid else {}

    def _headers(self):
        token = (self.bot.token_store.get("streamer") or {}).get("access_token")
        return {"Authorization": f"Bearer {token}", "Client-Id": self.bot.config.twitch_client_id,
                "Content-Type": "application/json"} if token else None

    async def _recompenses(self) -> dict[str, str]:
        """Trouve les récompenses créées par le bot (par titre), crée celles qui manquent ; {reward_id: mode}."""
        h = self._headers()
        if h is None:
            LOGGER.warning("Pas de token streamer : récompenses de points désactivées.")
            return {}
        owner = self.bot.config.owner_id
        modes = {}
        async with aiohttp.ClientSession() as s:
            async with s.get(HELIX, params={"broadcaster_id": owner, "only_manageable_rewards": "true"}, headers=h) as r:
                if r.status in (401, 403):
                    LOGGER.warning("Récompenses de points : refaire l'OAuth streamer avec channel:manage:redemptions "
                                   "(HTTP %s).", r.status)
                    return {}
                existantes = {rw.get("title"): rw["id"] for rw in (await r.json()).get("data") or []}
            for d in self.definitions:
                if d["titre"] in existantes:
                    modes[existantes[d["titre"]]] = d["mode"]
                    continue
                ancien = next((t for t in d.get("anciens", []) if t in existantes), None)
                if ancien:  # même récompense sous son ancien nom : on la renomme (garde son id, son coût, son état)
                    rid = existantes[ancien]
                    async with s.patch(HELIX, params={"broadcaster_id": owner, "id": rid}, headers=h,
                                       json={"title": d["titre"], "prompt": d["prompt"]}) as r:
                        if r.status == 200:
                            LOGGER.info("Récompense « %s » renommée en « %s ».", ancien, d["titre"])
                        else:
                            LOGGER.warning("Renommage de « %s » impossible (HTTP %s) : gardée sous l'ancien nom.",
                                           ancien, r.status)
                    modes[rid] = d["mode"]
                    continue
                # créée DÉSACTIVÉE : DanTek l'active dans le tableau de bord Twitch quand il veut la proposer
                body = {"title": d["titre"], "cost": d["cout"], "is_user_input_required": True, "is_enabled": False,
                        "prompt": d["prompt"], "is_global_cooldown_enabled": self.cooldown > 0,
                        "global_cooldown_seconds": max(self.cooldown, 1),
                        "should_redemptions_skip_request_queue": False, "background_color": "#2563EB"}
                async with s.post(HELIX, params={"broadcaster_id": owner}, headers=h, json=body) as r:
                    data = await r.json()
                    if r.status != 200:
                        LOGGER.warning("Création de « %s » impossible (HTTP %s) : %s", d["titre"], r.status, str(data)[:200])
                        continue
                    modes[data["data"][0]["id"]] = d["mode"]
                    LOGGER.info("Récompense « %s » créée, désactivée (%d points).", d["titre"], d["cout"])
        return modes

    async def demarrer(self):
        from twitchio import eventsub

        self.modes = await self._recompenses()
        if not self.modes:
            return
        try:  # un seul abonnement pour toutes les récompenses de la chaîne ; tri par identifiant dans recevoir()
            await self.bot.multi_subscribe([eventsub.ChannelPointsRedeemAddSubscription(
                broadcaster_user_id=self.bot.config.owner_id)])
        except Exception as exc:  # déjà abonné (409) : sans gravité
            LOGGER.info("Abonnement aux échanges de points : %s", exc)
        self._tache = asyncio.create_task(self._traiter())
        LOGGER.info("Récompenses vocales prêtes : %s", ", ".join(f"{m}" for m in self.modes.values()))

    def arreter(self):
        if self._tache:
            self._tache.cancel()

    def recevoir(self, payload):
        mode = self.modes.get(getattr(payload.reward, "id", None))
        if mode:
            self.file.put_nowait((mode, payload))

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
        finally:
            rep.cache_perdu(str(self.bot.config.owner_id))   # autre prompt passé sur le modèle
        return verdict.strip().upper().startswith("OUI")

    async def _traiter(self):
        while True:
            item = await self.file.get()
            mode, p = item if isinstance(item, tuple) else ("repondre", item)
            owner = self.bot.config.owner_id
            nom = getattr(p.user, "display_name", None) or getattr(p.user, "name", "viewer")
            brut = " ".join((p.user_input or "").split())[: self.max_car]
            # lecture : texte tel quel ; question : jetons de contrôle neutralisés (il entre dans le prompt du modèle)
            texte = brut if mode == "lire" else neutralize(brut)
            try:
                if not texte or (self.filtre and not await self._acceptable(texte)):
                    LOGGER.info("Points (%s) : message de %s refusé : « %s »", mode, nom, texte)
                    await p.refund(token_for=owner)
                    await self.bot.commandes._send_bot_message(
                        f"@{nom} je ne peux pas dire ça à voix haute, tes points sont remboursés.", owner)
                    continue
                if mode == "lire":
                    if not await self.oral.parler(f"{nom} dit : {texte}", affiche=texte, mode="lire", auteur=nom):
                        LOGGER.warning("Points : voix indisponible, remboursement de %s.", nom)
                        await p.refund(token_for=owner)
                        continue
                    await p.fulfill(token_for=owner)
                    LOGGER.info("Points (lire) : %s -> « %s »", nom, texte)
                    continue
                rep = self.bot.repondeur
                roles, months = self.bot.storage.last_roles(str(p.user.id))
                message = f"@{rep.chaine.bot_name} {texte}"
                inputs = await rep.build_inputs(Auteur(str(p.user.id), nom, roles, months), message, owner)
                msgs = rep.messages(inputs)
                # la question payée entre dans l'historique (comme une mention écrite), après le prompt qui y répond
                try:
                    self.bot.storage.log_chat_message_v1(owner, str(p.user.id), nom, f"(points de chaîne) {message}",
                                                         roles, months, False)
                except Exception as exc:
                    LOGGER.warning("Points : question non gardée dans l'historique (%s)", exc)
                from dantek_bot_twitch.ia.repondeur import PRIO_POINTS
                reponse = await rep.ask(msgs, PRIO_POINTS)
                if not reponse or not await self.oral.parler(reponse, mode="repondre", auteur=nom, question=texte):
                    LOGGER.warning("Points : pas de réponse ou voix indisponible, remboursement de %s.", nom)
                    await p.refund(token_for=owner)
                    continue
                envoye = None
                # avec l'overlay, la réponse s'affiche dans la fenêtre à l'écran au lieu du chat (RECOMPENSE_CHAT=1 : les deux)
                if self.dans_le_chat:
                    envoi = f"@{nom} {reponse}"
                    envoye = await self.bot.commandes._send_bot_message(envoi, owner)
                # dite à voix haute : dans l'historique de tous, envoyée dans le chat ou seulement à l'écran
                self.bot.storage.log_chat_message_v1(owner, str(self.bot.config.bot_id), rep.chaine.bot_name,
                                                     f"(à voix haute) @{nom} {reponse}", {"bot"}, 0, True)
                rep.journaliser(owner, str(p.user.id), nom, "points", msgs, reponse,
                                message_id=envoye if isinstance(envoye, str) else None)
                await p.fulfill(token_for=owner)
                LOGGER.info("Points (question) : %s -> « %s »", nom, reponse)
            except Exception as exc:
                LOGGER.exception("Points : erreur (%s), remboursement.", exc)
                try:
                    await p.refund(token_for=owner)
                except Exception:
                    pass
