"""Commandes texte créées par les viewers avec leurs points de chaîne, valables 7 jours.

Le viewer échange la récompense « Crée ta commande texte (7 jours) » en écrivant `!nom le texte`. La commande attend
la validation de DanTek (interface /admin, ou !accepte nom / !refuse nom dans le chat) : acceptée, elle est active 7 jours
puis se désactive toute seule (message dans le chat) ; refusée, Twitch rend les points au viewer.
Une seule commande par personne (active ou en attente). Chaque personne peut l'utiliser une fois par heure
(le streamer n'y est pas soumis). Validation : !accepte nom ou !accepte @viewer. Nom déjà pris ou invalide :
points remboursés. La récompense est créée DÉSACTIVÉE : DanTek l'active dans l'interface (/admin, Récompenses).

Réglages (.env) :
  COMMANDES_PERSO=1                 (0 pour couper)
  COMMANDE_PERSO_TITRE=Crée ta commande texte (7 jours)
  COMMANDE_PERSO_COUT=7000          COMMANDE_PERSO_JOURS=7          COMMANDE_PERSO_DELAI=3600 (secondes, par personne)
  COMMANDE_PERSO_VALIDATION=1       (0 : active tout de suite, sans validation)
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
# commandes du bot (et usuelles) qu'un viewer ne peut pas prendre ; toutes celles du chat y sont (test), elles
# marchent aussi à la voix (voix/commandes_orales.py)
RESERVEES = {"prediction", "prédiction", "prono", "pub", "correction", "corrige", "vote", "classement", "test", "discord", "love", "commandes", "commande", "accepte", "refuse", "mod", "ban", "sondage",
             "help", "aide", "so", "shoutout", "uptime", "followage", "title", "game", "planning", "raid",
             "redonnelargent", "anniv", "anniversaire", "rembourse"}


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
    # « sondage » : à la voix, une phrase qui le contient va aux sondages (« sondages », « sondage_du_jour » perdus)
    if nom in RESERVEES or "sondage" in nom:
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
        # validation par DanTek avant activation (COMMANDE_PERSO_VALIDATION=0 : active tout de suite)
        self.validation = e("COMMANDE_PERSO_VALIDATION", "1") == "1"
        self.reward_id: str | None = None
        self._taches: list[asyncio.Task] = []
        # après accepter / refuser : ce qui n'a pas marché (viewer pas prévenu, points pas rendus), dit à DanTek par
        # voix/commandes_orales.py ; "" si tout est bon
        self.dernier_probleme = ""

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
                               f"Validée par DanTek, active {self.jours} jours."),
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
            # une seule commande par personne (active ou en attente de validation)
            deja = self.bot.storage.commande_du_viewer(str(p.user.id), nom_viewer)
            if deja is not None:
                etat = "en attente de validation" if deja["statut"] == "attente" else "encore active"
                await p.refund(token_for=owner)
                await envoyer(f"@{nom_viewer} tu as déjà une commande (!{deja['nom']}, {etat}) : une seule par personne. "
                              f"Tes points sont remboursés.", owner)
                return
            if not self.bot.storage.creer_commande(nom, texte, nom_viewer, str(p.user.id), self.duree_s,
                                                   attente=self.validation, reward_id=self.reward_id or "",
                                                   redemption_id=str(getattr(p, "id", "") or "")):
                await p.refund(token_for=owner)
                await envoyer(f"@{nom_viewer} !{nom} existe déjà, choisis un autre nom. Tes points sont remboursés.", owner)
                return
            overlay = getattr(self.bot, "overlay", None)
            if self.validation:
                # l'échange reste « en attente » sur Twitch : validé ou remboursé quand DanTek décide
                await envoyer(f"@{nom_viewer} ta commande !{nom} est en attente de validation par DanTek.", owner)
                LOGGER.info("Commande perso !%s proposée par %s (en attente) : %s", nom, nom_viewer, texte)
                if overlay is not None:
                    overlay.diffuser("commande", nom=nom, auteur=nom_viewer, statut="attente")
                return
            await p.fulfill(token_for=owner)
            await envoyer(f"@{nom_viewer} ta commande !{nom} est active jusqu'au {self._fin(self.duree_s)} "
                          f"(utilisable une fois par heure par personne).", owner)
            LOGGER.info("Commande perso !%s créée par %s : %s", nom, nom_viewer, texte)
            if overlay is not None:
                overlay.diffuser("commande", nom=nom, auteur=nom_viewer, statut="active")
        except Exception as exc:
            LOGGER.exception("Commande perso : erreur (%s), remboursement.", exc)
            try:
                await p.refund(token_for=owner)
            except Exception:
                pass

    @staticmethod
    def _fin(duree_s: int) -> str:
        return datetime.fromtimestamp(datetime.now(PARIS).timestamp() + duree_s, PARIS).strftime("%d/%m à %Hh%M")

    # --- validation par DanTek ---

    async def _statut_twitch(self, reward_id: str, redemption_id: str, statut: str) -> bool:
        """Marque l'échange de points FULFILLED (validé) ou CANCELED (points rendus au viewer)."""
        h = self._headers()
        if h is None or not reward_id or not redemption_id:
            return False
        params = {"broadcaster_id": self.bot.config.owner_id, "reward_id": reward_id, "id": redemption_id}
        try:
            async with aiohttp.ClientSession() as s:
                async with s.patch(f"{HELIX}/redemptions", params=params, headers=h, json={"status": statut},
                                   timeout=aiohttp.ClientTimeout(total=10)) as r:
                    if r.status != 200:
                        LOGGER.warning("Échange %s -> %s : HTTP %s %s", redemption_id, statut, r.status, (await r.text())[:200])
                        return False
                    return True
        except Exception as exc:
            LOGGER.warning("Échange %s -> %s : %s", redemption_id, statut, exc)
            return False

    def _nom_en_attente(self, cible: str) -> str:
        """« capitaine », « !capitaine » ou « @Capitaine_Pixel » (la commande en attente de ce viewer) -> nom."""
        cible = (cible or "").strip()
        if cible.startswith("@"):
            c = self.bot.storage.commande_du_viewer(createur=cible[1:])
            return c["nom"] if c and c["statut"] == "attente" else cible
        return cible.lower().lstrip("!")

    async def accepter(self, nom: str) -> str | None:
        """DanTek accepte : active 7 jours à partir de maintenant, échange validé. Renvoie une erreur ou None."""
        self.dernier_probleme = ""
        c = self.bot.storage.accepter_commande(self._nom_en_attente(nom), self.duree_s)
        if c is None:
            return f"pas de commande en attente pour {nom}" if nom.startswith("@") else f"pas de commande !{nom.lstrip('!')} en attente"
        await self._statut_twitch(c.get("reward_id") or "", c.get("redemption_id") or "", "FULFILLED")
        if not await self._prevenir(
                f"@{c['createur']} ta commande !{c['nom']} est validée et active jusqu'au {self._fin(self.duree_s)} "
                f"(utilisable une fois par heure par personne)."):
            self.dernier_probleme = f"je n'ai pas pu prévenir {c['createur']} dans le chat"
        LOGGER.info("Commande perso !%s acceptée.", c["nom"])
        return None

    async def refuser(self, nom: str) -> str | None:
        """DanTek refuse : l'échange est annulé, Twitch rend les points au viewer."""
        self.dernier_probleme = ""
        c = self.bot.storage.refuser_commande(self._nom_en_attente(nom))
        if c is None:
            return f"pas de commande en attente pour {nom}" if nom.startswith("@") else f"pas de commande !{nom.lstrip('!')} en attente"
        points = bool(c.get("reward_id") and c.get("redemption_id"))
        rembourse = await self._statut_twitch(c.get("reward_id") or "", c.get("redemption_id") or "", "CANCELED")
        prevenu = await self._prevenir(
            f"@{c['createur']} ta commande !{c['nom']} n'a pas été retenue"
            + (", tes points sont remboursés." if rembourse else "."))
        problemes = []
        if points and not rembourse:
            problemes.append(f"les points de {c['createur']} n'ont pas été rendus, à faire dans le tableau de bord")
        if not prevenu:
            problemes.append(f"je n'ai pas pu prévenir {c['createur']} dans le chat")
        self.dernier_probleme = ", et ".join(problemes)
        LOGGER.info("Commande perso !%s refusée (remboursée : %s).", c["nom"], rembourse)
        return None

    async def _prevenir(self, texte: str) -> bool:
        """Message au viewer dans le chat ; False s'il n'est pas parti (Twitch injoignable, jeton…)."""
        try:
            return bool(await self.bot.commandes._send_bot_message(texte, self.bot.config.owner_id))
        except Exception as exc:
            LOGGER.warning("Message au viewer : %s", exc)
            return False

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
