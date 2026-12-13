"""Relance du chat muet en live gaming (analyse du 01/12/2026 au matin : aucun message pendant 105 min, aucune
question posée au chat ; demande de DanTek le 06/12).

En live, catégorie de jeu (pas dev), quand personne n'a écrit dans le chat depuis RELANCE_MINUTES (20 par défaut),
Dantekos pose une question au chat : message dans le chat et, si sa voix est branchée, à voix haute avec la fenêtre
de l'overlay. Le compte repart de zéro après chaque relance. Rien sur les scènes de pause et de fin (RELANCE_SCENES).
Réglages (.env) : RELANCE=0 coupe tout ; RELANCE_MINUTES=20 ; RELANCE_VOIX=0 pour le chat seulement ;
RELANCE_SCENES=PAUSE,FIN STREAM (scènes OBS sans relance, signalées par l'overlay).

13/12 (25 relances du 07 au 11/12, 6 suivies d'un message ; « Note du chat » deux fois le 08/12) :
  - tirage sans remise sur tout le live : une question ne revient pas avant que toutes soient passées, même si le bot
    redémarre (état gardé dans data/relance_live.json, lié à l'heure de début du live) ;
  - quand personne ne répond, l'attente s'allonge : 20 min, puis 40, puis 60 ; après RELANCE_MAX (4) relances sans
    réponse, plus rien tant que le chat reste muet. Un message du chat remet le compteur à zéro.
"""

import json
import random
from pathlib import Path

import asyncio
import logging
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

LOGGER = logging.getLogger("Relance")

MAX_SANS_REPONSE = int(os.getenv("RELANCE_MAX", "4"))
PALIERS = 3  # attente : 1, 2 puis 3 fois RELANCE_MINUTES

QUESTIONS = (
    "Le chat est bien calme… Vous auriez fait quoi, vous, à la place de DanTek ?",
    "Petit sondage : qui a déjà joué à {jeu} ici ? Dites-le dans le chat !",
    "Votre pronostic : DanTek s'en sort, ou ça finit mal ? Répondez dans le chat.",
    "Une astuce pour DanTek sur {jeu} ? C'est le moment de la donner dans le chat.",
    # {moment} : « ce soir » ou « aujourd'hui » selon l'heure (10/12 : « ce soir » en plein live du matin ;
    # DanTek : « On n'est pas le soir. Il faut vraiment que je lui apprenne à bien parler »)
    "Note du chat : sur 10, il joue comment DanTek {moment} ?",
    "Vous êtes toujours là ? Dites bonjour dans le chat, DanTek vous lit !",
    # 13/12 : six de plus, dans le style de celles qui ont fait répondre (interpeller, parier sur la suite)
    "Qui parie que DanTek se perd dans les cinq prochaines minutes ? Oui ou non dans le chat !",
    "Vous seriez allé où, vous, à sa place ? Dites-le dans le chat, DanTek va peut-être suivre votre idée.",
    "Sur {jeu}, vous êtes plutôt foncer tout droit ou fouiller chaque recoin ? Répondez dans le chat !",
    "Votre moment préféré du live jusqu'ici ? Racontez-le dans le chat.",
    "Vous jouez à quoi en ce moment, vous ? Dites-le dans le chat, ça donne des idées à DanTek.",
    "Le chat dort ? Un petit GG ou un petit F pour DanTek, ça compte aussi !",
)


def actif() -> bool:
    return os.getenv("RELANCE", "1") != "0"


def scenes_exclues() -> set[str]:
    return {s.strip().upper() for s in os.getenv("RELANCE_SCENES", "PAUSE,FIN STREAM").split(",") if s.strip()}


def doit_relancer(maintenant: float, debut_live: float, dernier_chat: float, derniere_relance: float,
                  silence_s: float) -> bool:
    """Vrai si personne n'a écrit depuis silence_s (compté depuis le début du live, le dernier message ou la dernière
    relance, le plus récent des trois)."""
    return maintenant - max(debut_live, dernier_chat, derniere_relance) >= silence_s


def moment(heure: int | None = None) -> str:
    """« ce soir » à partir de 18 h (heure de Paris), « aujourd'hui » avant : les lives du matin vont de 10 h à 14 h 30."""
    if heure is None:
        heure = datetime.now(ZoneInfo("Europe/Paris")).hour
    return "ce soir" if heure >= 18 or heure < 5 else "aujourd'hui"


def choisir(deja: list[int], jeu: str, rng=random) -> int:
    """Question pas encore posée dans ce live (au hasard) ; quand toutes sont passées, on repart, sans redire la
    dernière. Sans jeu connu, les questions qui le citent sont sautées."""
    possibles = [i for i in range(len(QUESTIONS)) if jeu or "{jeu}" not in QUESTIONS[i]]
    restantes = [i for i in possibles if i not in deja]
    if not restantes:
        derniere = deja[-1] if deja else None
        deja.clear()
        restantes = [i for i in possibles if i != derniere] or possibles
    return rng.choice(restantes)


def question(i: int, jeu: str, heure: int | None = None) -> str:
    q = QUESTIONS[i % len(QUESTIONS)]
    if "{jeu}" in q and not jeu:
        return QUESTIONS[0]
    return q.format(jeu=jeu, moment=moment(heure))


class Relance:
    def __init__(self, bot):
        self.bot = bot
        self.silence_s = int(os.getenv("RELANCE_MINUTES", "20")) * 60
        self.voix = os.getenv("RELANCE_VOIX", "1") != "0"
        self.derniere = 0.0
        self.deja: list[int] = []      # questions déjà posées dans ce live
        self.sans_reponse = 0          # relances d'affilée sans message du chat
        self._live: float | None = None
        data = getattr(getattr(bot, "config", None), "data_dir", None)
        self._fichier = Path(data) / "relance_live.json" if data else None
        self._tache: asyncio.Task | None = None

    def _suivre_live(self, debut: float) -> None:
        """Nouveau live : tout repart de zéro ; même live après un redémarrage du bot : on reprend l'état gardé."""
        if self._live is not None and abs(self._live - debut) < 60:
            return
        self._live, self.deja, self.sans_reponse, self.derniere = debut, [], 0, 0.0
        try:
            if self._fichier is not None and self._fichier.exists():
                e = json.loads(self._fichier.read_text(encoding="utf-8"))
                if abs(float(e.get("live", 0)) - debut) < 60:
                    self.deja = [int(i) for i in e.get("deja", []) if 0 <= int(i) < len(QUESTIONS)]
                    self.sans_reponse = int(e.get("sans_reponse", 0))
                    self.derniere = float(e.get("derniere", 0.0))
        except Exception as exc:
            LOGGER.warning("Relance : état du live illisible (%s), on repart de zéro.", exc)

    def _garder(self) -> None:
        if self._fichier is None:
            return
        try:
            self._fichier.write_text(json.dumps({"live": self._live, "deja": self.deja, "sans_reponse": self.sans_reponse,
                                                 "derniere": self.derniere}), encoding="utf-8")
        except Exception as exc:
            LOGGER.warning("Relance : état du live non gardé (%s)", exc)

    def attente(self) -> float:
        """Silence demandé avant la prochaine relance : 20 min, puis 40, puis 60 si personne ne répond."""
        return self.silence_s * min(1 + self.sans_reponse, PALIERS)

    def _debut_live(self) -> float | None:
        debut = getattr(getattr(self.bot, "live", None), "started_at", None)
        return debut.timestamp() if debut is not None else None

    def _gaming(self) -> bool:
        overlay = getattr(self.bot, "overlay", None)
        if overlay is not None:  # pas en Just Chatting : les questions parlent du jeu (09/12)
            neutre = getattr(overlay, "neutre", None)
            return overlay.univers() == "gaming" and not (neutre is not None and neutre())
        return True

    def _jeu(self) -> str:
        return (getattr(self.bot, "categorie_chaine", "") or getattr(getattr(self.bot, "live", None), "category", "")
                or "").strip()

    async def verifier(self, maintenant: float | None = None) -> str | None:
        maintenant = time.time() if maintenant is None else maintenant
        debut = self._debut_live()
        if debut is None or not self._gaming():
            return None
        if str(getattr(self.bot, "scene_obs", "") or "").strip().upper() in scenes_exclues():
            return None
        self._suivre_live(debut)
        dernier_chat = getattr(self.bot, "dernier_chat", 0.0) or 0.0
        if self.sans_reponse and dernier_chat > self.derniere:
            self.sans_reponse = 0  # le chat a répondu : on revient à 20 min
            self._garder()
        if self.sans_reponse >= MAX_SANS_REPONSE:
            return None
        attente = self.attente()
        if not doit_relancer(maintenant, debut, dernier_chat, self.derniere, attente):
            return None
        jeu = self._jeu()
        i = choisir(self.deja, jeu)
        texte = question(i, jeu)
        self.deja.append(i)
        self.derniere = maintenant
        self.sans_reponse += 1
        self._garder()
        LOGGER.info("Chat muet depuis %d min : relance « %s » (%d/%d sans réponse)", attente // 60, texte,
                    self.sans_reponse, MAX_SANS_REPONSE)
        commandes = getattr(self.bot, "commandes", None)
        if commandes is not None:
            await commandes._send_bot_message(texte, str(self.bot.config.owner_id))
        oral = getattr(self.bot, "oral", None)
        if self.voix and oral is not None:
            try:
                if not await oral.parler(texte):
                    LOGGER.info("Relance : voix indisponible, chat seulement.")
            except Exception as exc:
                LOGGER.warning("Relance : erreur de voix (%s)", exc)
        return texte

    async def _boucle(self) -> None:
        await asyncio.sleep(30)
        while True:
            try:
                await self.verifier()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOGGER.warning("Relance du chat : %s", exc)
            await asyncio.sleep(30)

    def demarrer(self) -> None:
        self._tache = asyncio.create_task(self._boucle())
        LOGGER.info("Relance du chat : après %d min sans message, en live gaming.", self.silence_s // 60)

    def arreter(self) -> None:
        if self._tache is not None:
            self._tache.cancel()
