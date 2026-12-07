"""Anniversaires fêtés par Dantekos (idée de DanTek, 07/12/2026).

1. Anniversaire de naissance : le viewer donne lui-même son jour, `!anniv 12/03` (jour et mois seulement, jamais
   l'année : pas d'âge révélé en live) ; `!anniv` rappelle la date notée, `!anniv oubli` l'efface.
   Le jour J (heure de Paris), à son premier message, Dantekos lui souhaite.
2. Anniversaire de follow : 1 mois, 3 mois, 6 mois, 1 an, 2 ans… La date de follow vient de Twitch (déjà lue pour les
   profils de l'IA, en cache dans viewer_follows). Fêté au premier message du viewer dans les 7 jours qui suivent
   (il n'écrit pas forcément le jour même).
Chaque anniversaire n'est fêté qu'une fois par viewer (table anniversaires_fetes). Message dans le chat, et Dantekos le
dit à voix haute si la voix est là.
Réglages (.env) : ANNIVERSAIRES=0 coupe tout ; ANNIV_VOIX=0 : chat seulement.
"""

import asyncio
import logging
import os
import re
from datetime import date, datetime, timedelta

from dantek_bot_twitch.ia.prompt_v1 import PARIS_TZ

LOGGER = logging.getLogger("Anniversaires")

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]
FENETRE_FOLLOW = 7  # jours après la date pendant lesquels un anniversaire de follow peut encore être fêté
PALIERS_MOIS = (1, 3, 6)  # puis chaque année


def actif() -> bool:
    return os.getenv("ANNIVERSAIRES", "1") != "0"


def aujourd_hui() -> date:
    return datetime.now(PARIS_TZ).date()


def lire_date(texte: str) -> tuple[int, int] | None:
    """« 12/03 », « 12-3 », « 12.03 », « 12 mars » -> (12, 3) ; None si ce n'est pas une date valide."""
    t = " ".join((texte or "").lower().split())
    m = re.fullmatch(r"(\d{1,2})\s*[/.\-]\s*(\d{1,2})", t)
    if m:
        jour, mois = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"(\d{1,2})(?:er)?\s+([a-zéû]+)", t)
        if not m:
            return None
        noms = [n.replace("é", "e").replace("û", "u") for n in MOIS]
        mot = m.group(2).replace("é", "e").replace("û", "u")
        cand = [i for i, n in enumerate(noms, 1) if n.startswith(mot) and len(mot) >= 3]
        if len(cand) != 1:
            return None
        jour, mois = int(m.group(1)), cand[0]
    try:
        date(2024, mois, jour)  # 2024 : bissextile, le 29/02 est accepté
    except ValueError:
        return None
    return jour, mois


def en_clair(jour: int, mois: int) -> str:
    return f"{'1er' if jour == 1 else jour} {MOIS[mois - 1]}"


def est_son_anniversaire(jour: int, mois: int, ajd: date) -> bool:
    if (jour, mois) == (ajd.day, ajd.month):
        return True
    # né un 29/02 : fêté le 28/02 les années non bissextiles
    if (jour, mois) == (29, 2) and (ajd.month, ajd.day) == (2, 28):
        try:
            date(ajd.year, 2, 29)
        except ValueError:
            return True
    return False


def ajouter_mois(d: date, n: int) -> date:
    m = d.month - 1 + n
    annee, mois = d.year + m // 12, m % 12 + 1
    jour = d.day
    while True:
        try:
            return date(annee, mois, jour)
        except ValueError:
            jour -= 1  # 31 -> dernier jour du mois


def palier_follow(follow: date, ajd: date) -> tuple[str, str] | None:
    """(clé, libellé) du palier atteint dans les FENETRE_FOLLOW derniers jours, ou None."""
    mois_ecoules = (ajd.year - follow.year) * 12 + ajd.month - follow.month + 1
    for n in range(mois_ecoules, 0, -1):
        if n not in PALIERS_MOIS and n % 12:
            continue
        jour_j = ajouter_mois(follow, n)
        if jour_j <= ajd <= jour_j + timedelta(days=FENETRE_FOLLOW):
            if n % 12 == 0:
                ans = n // 12
                return f"{ans}an", ("1 an" if ans == 1 else f"{ans} ans")
            return f"{n}mois", f"{n} mois"
        if jour_j < ajd - timedelta(days=FENETRE_FOLLOW):
            return None
    return None


def phrase_naissance(nom: str) -> str:
    return f"Joyeux anniversaire {nom} ! 🎂 Toute la commu te souhaite une super journée !"


def phrase_follow(nom: str, libelle: str) -> str:
    return f"{nom}, ça fait {libelle} que tu suis la chaîne ! 🎉 Merci d'être là, joyeux anniversaire de follow !"


class Anniversaires:
    def __init__(self, bot):
        self.bot = bot
        self._en_cours: set[str] = set()   # viewers dont le message est en train d'être vérifié
        self._taches: set[asyncio.Task] = set()
        self._verrou_voix = asyncio.Lock()

    @property
    def storage(self):
        return getattr(self.bot, "storage", None)

    # --- !anniv ---

    def commande(self, viewer_id: str, nom: str, texte: str) -> str:
        s = self.storage
        if s is None:
            return ""
        t = " ".join((texte or "").split())
        if t.lower() in ("oubli", "oublie", "efface", "supprime", "stop"):
            return (f"C'est effacé, {nom} : je ne fêterai plus ton anniversaire."
                    if s.effacer_anniversaire(viewer_id) else f"{nom}, je n'avais pas ta date d'anniversaire.")
        if not t:
            note = s.anniversaire(viewer_id)
            if note:
                return (f"{nom}, ton anniversaire est noté le {en_clair(*note)}. "
                        "« !anniv oubli » pour l'effacer.")
            return "Donne-moi ton jour d'anniversaire (jour et mois seulement) : !anniv 12/03"
        d = lire_date(t)
        if d is None:
            return f"{nom}, je n'ai pas compris la date. Exemple : !anniv 12/03 (jour/mois, sans l'année)."
        s.noter_anniversaire(viewer_id, nom, *d)
        LOGGER.info("Anniversaire noté : %s le %s", nom, en_clair(*d))
        return f"C'est noté {nom} : je te le souhaiterai le {en_clair(*d)} 🎂"

    # --- messages du chat ---

    def au_message(self, viewer_id: str, nom: str, channel_id: str, roles: set[str] | None = None) -> None:
        """Appelé à chaque message (non bloquant) : fête l'anniversaire du viewer si c'est le jour."""
        if not viewer_id or self.storage is None or "broadcaster" in (roles or set()) or viewer_id in self._en_cours:
            return
        self._en_cours.add(viewer_id)
        t = asyncio.create_task(self._verifier(viewer_id, nom, channel_id))
        self._taches.add(t)
        t.add_done_callback(self._taches.discard)
        t.add_done_callback(lambda _: self._en_cours.discard(viewer_id))

    async def _date_follow(self, viewer_id: str) -> date | None:
        rep = getattr(self.bot, "repondeur", None)
        if rep is not None:
            return await rep._followed_at(viewer_id)   # Twitch, avec cache
        cache = self.storage.get_follow(viewer_id)
        return date.fromisoformat(cache[0][:10]) if cache and cache[0] else None

    async def _verifier(self, viewer_id: str, nom: str, channel_id: str, ajd: date | None = None) -> list[str]:
        s, ajd = self.storage, ajd or aujourd_hui()
        fetes = []
        try:
            note = s.anniversaire(viewer_id)
            if note and est_son_anniversaire(*note, ajd) and s.marquer_fete(viewer_id, "naissance", str(ajd.year)):
                fetes.append(phrase_naissance(nom))
            follow = await self._date_follow(viewer_id)
            if follow is not None:
                p = palier_follow(follow, ajd)
                if p and s.marquer_fete(viewer_id, "follow", p[0]):
                    fetes.append(phrase_follow(nom, p[1]))
        except Exception as exc:
            LOGGER.warning("Anniversaire de %s non vérifié : %s", nom, exc)
            return []
        for texte in fetes:
            LOGGER.info("Anniversaire fêté : %s", texte)
            await self._annoncer(texte, nom, channel_id)
        return fetes

    async def _annoncer(self, texte: str, nom: str, channel_id: str) -> None:
        cmds = getattr(self.bot, "commandes", None)
        if cmds is not None:
            await cmds._send_bot_message(texte, channel_id or str(self.bot.config.owner_id))
        oral = getattr(self.bot, "oral", None)
        if oral is not None and os.getenv("ANNIV_VOIX", "1") != "0":
            async with self._verrou_voix:
                try:
                    await oral.parler(texte, mode="lire", auteur=nom)
                except Exception as exc:
                    LOGGER.warning("Anniversaire de %s : erreur de voix (%s)", nom, exc)

    def arreter(self) -> None:
        for t in list(self._taches):
            t.cancel()
