"""Salut de Tekia au début du live (demande de DanTek le 19/12/2026).

Quand le live commence (Helix /streams passe à « en cours », vu par la boucle de contexte toutes les 2 min), Tekia
écrit un bonjour au chat, une seule fois par live : l'état est gardé dans data/salut_live.json, lié à l'heure de
début, pour qu'un redémarrage du bot en plein live ne la fasse pas resaluer. Rien si le bot démarre plus de
SALUT_FENETRE_MIN (5) minutes après le début du live.

Le texte vient du modèle (consigne donnée comme une demande de DanTek, avec le jeu et le titre du live) ; s'il ne
répond pas ou répond hors sujet, une phrase toute faite. Le message entre dans l'historique comme les autres
messages du bot. Réglages (.env) : SALUT=0 coupe ; SALUT_FENETRE_MIN=5.
"""

import json
import logging
import os
import random
import time
from pathlib import Path

LOGGER = logging.getLogger("Salut")

SECOURS = (
    "Salut le chat, le live commence ! Installez-vous bien.",
    "Bonjour à tous, c'est parti pour le live ! Dites-moi d'où vous regardez.",
    "Hello le chat ! Le live démarre, n'hésitez pas à dire bonjour.",
)
CONSIGNE = ("@{bot} le live vient de commencer ({jeu}, titre « {titre} »). Souhaite la bienvenue au chat en une phrase courte, "
            "sans t'adresser à moi.")


def actif() -> bool:
    return os.getenv("SALUT", "1") != "0"


def texte_valable(texte: str | None) -> bool:
    """Le modèle a bien salué : pas vide, pas trop long, pas de réponse à DanTek ni de refus."""
    t = (texte or "").strip()
    if not t or len(t) > 220 or t.startswith("@"):
        return False
    bas = t.lower()
    return not any(m in bas for m in ("dantek, ", "je ne sais pas", "je n'ai rien capté", "redemande"))


class Salut:
    def __init__(self, bot):
        self.bot = bot
        self.fenetre_s = int(os.getenv("SALUT_FENETRE_MIN", "5")) * 60
        data = getattr(getattr(bot, "config", None), "data_dir", None)
        self._fichier = Path(data) / "salut_live.json" if data else None
        self._fait: float | None = None   # début du live déjà salué
        try:
            if self._fichier is not None and self._fichier.exists():
                self._fait = float(json.loads(self._fichier.read_text(encoding="utf-8")).get("live", 0)) or None
        except Exception as exc:
            LOGGER.warning("Salut : état illisible (%s)", exc)

    def a_saluer(self, debut: float | None, maintenant: float | None = None) -> bool:
        maintenant = time.time() if maintenant is None else maintenant
        if debut is None:
            return False
        if self._fait is not None and abs(self._fait - debut) < 60:
            return False   # déjà salué (même live, bot redémarré)
        return 0 <= maintenant - debut <= self.fenetre_s

    def _garder(self, debut: float) -> None:
        self._fait = debut
        if self._fichier is None:
            return
        try:
            self._fichier.write_text(json.dumps({"live": debut}), encoding="utf-8")
        except Exception as exc:
            LOGGER.warning("Salut : état non gardé (%s)", exc)

    async def _texte(self) -> str:
        rep = getattr(self.bot, "repondeur", None)
        if rep is None:
            return random.choice(SECOURS)
        from dantek_bot_twitch.ia.repondeur import PRIO_CHAT, Auteur
        live = getattr(self.bot, "live", None)
        jeu = (getattr(self.bot, "categorie_chaine", "") or getattr(live, "category", "") or "").strip() or "live"
        titre = (getattr(live, "title", "") or "").strip()[:120]   # varie d un live à l autre (réponses à température 0)
        owner = str(self.bot.config.owner_id)
        nom = self.bot.storage.display_name(owner) or "DanTek"
        try:
            inputs = await rep.build_inputs(Auteur(owner, nom, {"broadcaster"}),
                                            CONSIGNE.format(bot=rep.chaine.bot_name, jeu=jeu, titre=titre), owner)
            texte = await rep.ask(rep.messages(inputs), PRIO_CHAT)
        except Exception as exc:
            LOGGER.warning("Salut : IA en erreur (%s), phrase toute faite.", exc)
            return random.choice(SECOURS)
        if texte_valable(texte):
            return texte.strip()
        LOGGER.info("Salut : réponse de l'IA écartée (%r), phrase toute faite.", texte)
        return random.choice(SECOURS)

    async def verifier(self, maintenant: float | None = None) -> str | None:
        debut = getattr(getattr(self.bot, "live", None), "started_at", None)
        debut = debut.timestamp() if debut is not None else None
        if not self.a_saluer(debut, maintenant):
            return None
        self._garder(debut)   # avant l'envoi : jamais deux saluts, même si l'envoi échoue
        texte = await self._texte()
        owner = str(self.bot.config.owner_id)
        commandes = getattr(self.bot, "commandes", None)
        if commandes is None or not await commandes._send_bot_message(texte, owner):
            LOGGER.warning("Salut : envoi dans le chat impossible.")
            return None
        rep = getattr(self.bot, "repondeur", None)
        storage = getattr(self.bot, "storage", None)
        if rep is not None and storage is not None:   # dans l'historique, comme les autres messages du bot
            try:
                storage.log_chat_message_v1(owner, str(self.bot.config.bot_id), rep.chaine.bot_name, texte,
                                            {"bot"}, 0, True)
            except Exception as exc:
                LOGGER.warning("Salut : non gardé dans l'historique (%s)", exc)
        LOGGER.info("Début du live : Tekia salue le chat « %s »", texte)
        return texte
