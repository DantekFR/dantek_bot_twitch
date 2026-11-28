"""Commandes texte créées par les viewers avec leurs points de chaîne, valables 7 jours.

Le viewer échange la récompense « Crée ta commande texte (7 jours) » en écrivant `!nom le texte` : le bot crée la
commande, la confirme dans le chat, et la désactive tout seul au bout de 7 jours (message dans le chat).
Chaque personne peut l'utiliser une fois par heure (le streamer n'y est pas soumis). Nom déjà pris ou invalide :
points remboursés. La récompense est créée DÉSACTIVÉE : DanTek l'active dans l'interface (/admin, Récompenses).

Réglages (.env) :
  COMMANDES_PERSO=1                 (0 pour couper)
  COMMANDE_PERSO_TITRE=Crée ta commande texte (7 jours)
  COMMANDE_PERSO_COUT=7000          COMMANDE_PERSO_JOURS=7          COMMANDE_PERSO_DELAI=3600 (secondes, par personne)
"""

import asyncio
import logging
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import aiohttp

from dantek_bot_twitch.utils.ratelimit import Delai, en_clair

LOGGER = logging.getLogger("CommandesPerso")
HELIX = "https://api.twitch.tv/helix/channel_points/custom_rewards"
PARIS = ZoneInfo("Europe/Paris")
NOM_VALIDE = re.compile(r"^[a-z0-9_àâäéèêëîïôöùûüç]{2,20}$")
LIEN = re.compile(r"(https?://|www\.|\b[\w-]+\.(com|fr|net|org|gg|tv|io|ly|me|xyz)\b)", re.IGNORECASE)
# commandes du bot (et usuelles) qu'un viewer ne peut pas prendre
RESERVEES = {"corrige", "vote", "classement", "test", "discord", "love", "commandes", "commande", "mod", "ban",
             "help", "aide", "so", "shoutout", "uptime", "followage", "title", "game"}


def analyser(saisie: str) -> tuple[str, str] | str:
    """« !capitaine Mon capitaine est le meilleur » -> ("capitaine", "Mon capitaine est le meilleur"),
    ou un message d'erreur (str) à renvoyer au viewer."""
    saisie = " ".join((saisie or "").split())
    if not saisie:
        return "écris le nom de ta commande puis son texte, par exemple : !capitaine Mon capitaine est le meilleur"
    tete, _, texte = saisie.partition(" ")
    nom = tete.lstrip("!").lower().rstrip(":")
    if not NOM_VALIDE.match(nom):
        return "nom de commande invalide (2 à 20 lettres, chiffres ou _), par exemple : !capitaine Mon texte"
    if nom in RESERVEES:
        return f"!{nom} est réservée au bot, choisis un autre nom"
    texte = texte.strip()
    if not texte:
        return f"il manque le texte de !{nom} (écris-le après le nom)"
    if LIEN.search(texte):
        return "pas de lien dans les commandes"
    if texte.startswith(("/", ".")):
        texte = texte.lstrip("/.").strip()
    return nom, texte[:300]


class CommandesPerso:
    def __init__(self, bot):
        self.bot = bot
        e = os.getenv
        self.titre = e("COMMANDE_PERSO_TITRE", "Crée ta commande texte (7 jours)")
        self.cout = int(e("COMMANDE_PERSO_COUT", "7000"))
        self.jours = int(e("COMMANDE_PERSO_JOURS", "7"))
        self.delai = Delai(float(e("COMMANDE_PERSO_DELAI", "3600")))
        self.reward_id: str | None = None
        self._taches: list[asyncio.Task] = []

    @property
    def duree_s(self) -> int:
        return self.jours * 86400

    # --- récompense de points ---

    def _headers(self):
        token = (self.bot.token_store.get("streamer") or {}).get("access_token")
        return {"Authorization": f"Bearer {token}", "Client-Id": self.bot.config.twitch_client_id,
                "Content-Type": "application/json"} if token else None

    async def _recompense(self) -> str | None:
        """Trouve la récompense du bot (par titre) ou la crée, désactivée."""
        h = self._headers()
        if h is None:
            LOGGER.warning("Pas de token streamer : récompense « %s » indisponible.", self.titre)
            return None
        owner = self.bot.config.owner_id
        async with aiohttp.ClientSession() as s:
            async with s.get(HELIX, params={"broadcaster_id": owner, "only_manageable_rewards": "true"}, headers=h) as r:
                if r.status != 200:
                    LOGGER.warning("Récompenses de points : HTTP %s (scope channel:manage:redemptions ?)", r.status)
                    return None
                for rw in (await r.json()).get("data") or []:
                    if rw.get("title") == self.titre:
                        return rw["id"]
            body = {"title": self.titre, "cost": self.cout, "is_user_input_required": True, "is_enabled": False,
                    "prompt": (f"Écris le nom puis le texte, ex. : !capitaine Mon capitaine est le meilleur. "
                               f"Active {self.jours} jours, 1 fois par heure par personne."),
                    "background_color": "#E8A317", "should_redemptions_skip_request_queue": False}
            async with s.post(HELIX, params={"broadcaster_id": owner}, headers=h, json=body) as r:
                data = await r.json()
                if r.status != 200:
                    LOGGER.warning("Création de « %s » impossible (HTTP %s) : %s", self.titre, r.status, str(data)[:200])
                    return None
                LOGGER.info("Récompense « %s » créée, désactivée (%d points).", self.titre, self.cout)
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
        self._taches.append(asyncio.create_task(self._expiration()))
        LOGGER.info("Commandes perso prêtes : %d active(s), récompense %s.", len(self.bot.storage.liste_commandes()),
                    "trouvée" if self.reward_id else "absente")

    def arreter(self):
        for t in self._taches:
            t.cancel()

    def recevoir(self, payload) -> bool:
        """Échange de points : traité ici si c'est notre récompense."""
        if not self.reward_id or getattr(payload.reward, "id", None) != self.reward_id:
            return False
        t = asyncio.create_task(self.traiter(payload))
        self._taches.append(t)
        t.add_done_callback(lambda x: x in self._taches and self._taches.remove(x))
        return True

    async def traiter(self, p) -> None:
        owner = self.bot.config.owner_id
        nom_viewer = getattr(p.user, "display_name", None) or getattr(p.user, "name", "viewer")
        envoyer = self.bot.commandes._send_bot_message
        try:
            r = analyser(p.user_input)
            if isinstance(r, str):
                await p.refund(token_for=owner)
                await envoyer(f"@{nom_viewer} {r}. Tes points sont remboursés.", owner)
                return
            nom, texte = r
            if not self.bot.storage.creer_commande(nom, texte, nom_viewer, str(p.user.id), self.duree_s):
                await p.refund(token_for=owner)
                await envoyer(f"@{nom_viewer} !{nom} existe déjà, choisis un autre nom. Tes points sont remboursés.", owner)
                return
            await p.fulfill(token_for=owner)
            fin = datetime.now(PARIS).timestamp() + self.duree_s
            jour = datetime.fromtimestamp(fin, PARIS).strftime("%d/%m à %Hh%M")
            await envoyer(f"@{nom_viewer} ta commande !{nom} est active jusqu'au {jour} "
                          f"(utilisable une fois par heure par personne).", owner)
            LOGGER.info("Commande perso !%s créée par %s : %s", nom, nom_viewer, texte)
            overlay = getattr(self.bot, "overlay", None)
            if overlay is not None:
                overlay.diffuser("commande", nom=nom, auteur=nom_viewer)
        except Exception as exc:
            LOGGER.exception("Commande perso : erreur (%s), remboursement.", exc)
            try:
                await p.refund(token_for=owner)
            except Exception:
                pass

    # --- utilisation dans le chat ---

    def reponse(self, texte_message: str, viewer_id: str, viewer: str, roles: set[str]) -> str | None:
        """Texte à envoyer si le message appelle une commande perso active ; None sinon (ou en attente, sans spam)."""
        m = re.match(r"^!(\S+)", (texte_message or "").strip())
        if not m:
            return None
        nom = m.group(1).lower()
        cmd = self.bot.storage.commande_active(nom)
        if cmd is None:
            return None
        cle = f"{nom}:{viewer_id or viewer}"
        ok, avertir = self.delai.essayer(cle, roles)
        if not ok:
            return f"@{viewer} tu pourras réutiliser !{nom} dans {en_clair(self.delai.restant(cle))}." if avertir else None
        self.bot.storage.utiliser_commande(nom)
        return cmd["texte"]

    # --- expiration ---

    async def _expiration(self):
        while True:
            try:
                for c in self.bot.storage.expirer_commandes():
                    LOGGER.info("Commande perso !%s expirée (créée par %s).", c["nom"], c["createur"])
                    await self.bot.commandes._send_bot_message(
                        f"La commande !{c['nom']} de {c['createur']} a expiré après {self.jours} jours. Merci à toi !",
                        self.bot.config.owner_id)
            except Exception as exc:
                LOGGER.warning("Expiration des commandes perso : %s", exc)
            await asyncio.sleep(60)
