"""Sondages Twitch lancés par DanTek ou un modo, par la commande !sondage ou à l'oral (Alt+B). Demande du 06/12/2026
(idée venue du chat le 30/11 ; DanTek : « ce sera prévu »).

Ce sont les vrais sondages de Twitch : le chat vote dans l'interface de Twitch, une voix par compte.
- POST /polls lance le sondage ; GET /polls toutes les 3 s suit les votes ; PATCH /polls l'arrête avant la fin.
- Il faut le scope channel:manage:polls sur le jeton « streamer », et une chaîne affiliée.
- Dantekos annonce le sondage à la voix, puis lit le résultat.
- Le cadre « sondage » de la page principale de l'overlay montre les votes en direct.

Chat : !sondage Quel boss ensuite ? | Le dragon | La forteresse | 3 min
       (ou « !sondage Quel boss ensuite ? Le dragon ou la forteresse »)
       !sondage fin (résultat tout de suite)     !sondage annule (retiré, sans résultat)
Oral, Alt+C (touche des commandes, jamais envoyée à l'IA) : « sondage : quel boss ensuite ? Le dragon ou la forteresse,
       3 minutes »     « fin du sondage »     « annule le sondage »
Oral, Alt+B (touche des questions à l'IA, filet de sécurité) : « Dantekos, lance un sondage : … », « Dantekos, fin du
       sondage » ; seuls des mots comme « Dantekos », « lance », « un » peuvent alors précéder « sondage ».
Réglages (.env) : SONDAGES=0 coupe tout ; SONDAGE_DUREE=120 (secondes, de 15 à 1800 ; durée par défaut).
"""

import asyncio
import logging
import os
import re
import time
from dataclasses import dataclass, field

import aiohttp

LOGGER = logging.getLogger("Sondage")
HELIX = "https://api.twitch.tv/helix/polls"
SCOPES = ("channel:manage:polls",)
TITRE_MAX, CHOIX_MAX, NB_MAX = 60, 25, 5          # limites de Twitch
ACTIFS = ("ACTIVE",)

NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9,
           "dix": 10, "quinze": 15, "vingt": 20, "trente": 30, "quarante-cinq": 45}
RE_DUREE = re.compile(r"[,;.]?\s*\b(?:pendant|durant|sur|en|pour|durée(?:\s+de)?)\s+(\d+|" + "|".join(NOMBRES) +
                      r")\s*(minutes?|mn|min|secondes?|sec|s)\b\.?", re.IGNORECASE)
RE_DUREE_SEULE = re.compile(r"(\d+|" + "|".join(NOMBRES) + r")\s*(minutes?|mn|min|secondes?|sec|s)", re.IGNORECASE)
# durée dite à la fin, sans « pendant » : « … le dragon ou la forteresse, 3 minutes. » (pas « 5 minutes ou 10 minutes »,
# ni « maintenant ou dans 5 minutes », qui sont des choix)
RE_DUREE_FIN = re.compile(r"(?:[,;.]\s*|(?<!\bou)(?<!\bet)(?<!\bdans)\s+)\b(\d+|" + "|".join(NOMBRES) +
                          r")\s*(minutes?|mn|min|secondes?|sec)\s*[.!]?\s*$", re.IGNORECASE)
RE_SEPARATEURS = re.compile(r"\s*(?:[,;/]|\bou bien\b|\bou alors\b|\bou\b|\bsoit\b)\s*", re.IGNORECASE)
RE_NUMERO_CHOIX = re.compile(r"\b(?:choix|réponse)\s*(?:n°|numéro)?\s*(?:\d|un|une|deux|trois|quatre|cinq|[a-e])\b\s*:?",
                             re.IGNORECASE)
MOT = re.compile(r"[\w'’-]+")
# Mots qui peuvent précéder « sondage » dans une demande orale (Whisper écrit « Dantekos » de plusieurs façons)
AVANT_LANCER = {"dantekos", "dantecos", "dantekoss", "dante", "cos", "kos", "cosse", "lance", "lances", "lancer", "fais",
                "fait", "faire", "crée", "créé", "cree", "créer", "creer", "démarre", "demarre", "ouvre", "nouveau",
                "un", "le", "petit", "allez", "vas-y", "vas", "y", "ok", "okay", "bon", "alors", "on", "peux", "tu",
                "est-ce", "que", "hop", "go", "eh", "hé", "he", "dis", "moi", "nous", "s'il", "te", "plaît", "plait",
                "s'te", "stp", "lançons", "faisons", "et", "maintenant", "aller"}
MOTS_FIN = {"fin", "termine", "terminer", "arrête", "arrete", "arrêter", "arreter", "stop", "stoppe", "ferme", "fermer",
            "clôture", "cloture", "clôturer", "clos", "finis", "finir", "du", "au", "la"}
MOTS_ANNULE = {"annule", "annuler", "supprime", "supprimer", "retire", "retirer", "efface", "effacer"}


@dataclass
class Demande:
    """Un sondage à lancer (question, 2 à 5 choix, durée en secondes) ou une erreur à dire à DanTek."""
    question: str = ""
    choix: list[str] = field(default_factory=list)
    duree: int = 120
    erreur: str = ""


def duree_defaut() -> int:
    v = os.getenv("SONDAGE_DUREE", "120").strip()
    return max(15, min(1800, int(v) if v.isdigit() else 120))


def actif() -> bool:
    return os.getenv("SONDAGES", "1") != "0"


def _couper(texte: str, maxi: int) -> str:
    """Coupe au dernier mot entier qui tient dans `maxi` caractères."""
    texte = " ".join(texte.split())
    if len(texte) <= maxi:
        return texte
    coupe = texte[:maxi + 1].rsplit(" ", 1)[0]
    return (coupe if len(coupe) >= maxi // 2 else texte[:maxi]).rstrip(" ,;:-")


def _propre(s: str) -> str:
    s = re.sub(r"^\W+|[\s.,;:!…]+$", "", s.strip(), flags=re.UNICODE)
    s = re.sub(r"^(?:soit|alors|et)\s+", "", s, flags=re.IGNORECASE)
    return s[:1].upper() + s[1:] if s else s


def decouper_choix(texte: str, et_aussi: bool = False) -> list[str]:
    texte = RE_NUMERO_CHOIX.sub(",", texte)
    morceaux = RE_SEPARATEURS.split(texte)
    if et_aussi:   # « entre le dragon et la forteresse »
        morceaux = [x for m in morceaux for x in re.split(r"\s+et\s+", m)]
    vus, choix = set(), []
    for m in morceaux:
        c = _propre(m)
        if c and c.lower() not in vus:
            vus.add(c.lower())
            choix.append(c)
    return choix


def analyser(texte: str, duree: int | None = None) -> Demande:
    """Question, choix et durée d'un sondage écrit (« … ? A | B | 3 min ») ou dit (« … ? A ou B, pendant 3 minutes »)."""
    d = Demande(duree=duree or duree_defaut())
    t = " ".join((texte or "").replace("’", "'").split())
    m = RE_DUREE.search(t) or ("|" not in t and RE_DUREE_FIN.search(t))
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NOMBRES[m.group(1).lower()]
        d.duree = max(15, min(1800, n * 60 if m.group(2).lower().startswith("m") else n))
        t = (t[:m.start()] + " " + t[m.end():]).strip()
    t = re.sub(r"^[\s:,.\-–]+", "", t)
    t = re.sub(r"^(?:sur|pour savoir|pour|à propos de|concernant|la question|question)\s*:?\s+", "", t, flags=re.IGNORECASE)
    et_aussi = False
    if "|" in t:
        parts = t.split("|")
        if len(parts) > 2 and (m := RE_DUREE_SEULE.fullmatch(parts[-1].strip())):   # « … | 3 min » en dernier
            n = int(m.group(1)) if m.group(1).isdigit() else NOMBRES[m.group(1).lower()]
            d.duree = max(15, min(1800, n * 60 if m.group(2).lower().startswith("m") else n))
            parts = parts[:-1]
        question, choix = parts[0], [c for p in parts[1:] for c in [_propre(p)] if c]
    else:
        if "?" in t:
            question, reste = t.split("?", 1)
        elif (m := re.search(r"\s(?:entre|choix|les choix sont|réponses?)\s*:?\s", t, re.IGNORECASE)):
            question, reste = t[:m.start()], t[m.end():]
            et_aussi = m.group(0).strip().lower().startswith("entre")
        elif ":" in t:
            question, reste = t.rsplit(":", 1)
        elif re.search(r"[,.]", t):
            question, reste = re.split(r"[,.]", t, maxsplit=1)
        else:
            question, reste = t, ""
        choix = decouper_choix(reste, et_aussi)
    question = _propre(question)
    if not question:
        d.erreur = "il manque la question"
        return d
    if not question.endswith("?"):
        question = _couper(question, TITRE_MAX - 2) + " ?"
    d.question = _couper(question, TITRE_MAX)
    if len(choix) < 2:
        d.erreur = "il me faut au moins deux choix, séparés par « ou »"
        return d
    if len(choix) > NB_MAX:
        d.erreur = f"{NB_MAX} choix au plus"
        return d
    d.choix = [_couper(c, CHOIX_MAX) for c in choix]
    return d


def analyser_oral(texte: str, strict: bool = True) -> tuple[str, Demande | None] | None:
    """Phrase dite à Dantekos : ("lancer", demande), ("fin", None), ("annule", None) ; None si ce n'est pas un sondage.

    strict (Alt+B, la touche des questions à l'IA) : seuls des mots comme « Dantekos », « lance », « un » peuvent précéder
    « sondage », pour que « c'est quoi un sondage ? » reste une question. Non strict (Alt+C, la touche des commandes) :
    tout ce qui parle de sondage est une commande (« je voudrais un sondage : … »)."""
    t = " ".join((texte or "").replace("’", "'").split())
    m = re.search(r"\bsondages?\b", t, re.IGNORECASE)
    if not m:
        return None
    avant = [w.lower() for w in MOT.findall(t[:m.start()])]
    apres = t[m.end():].strip()
    if len(avant) > 9:
        return None
    morceaux = [p for w in avant for p in w.split("-") if p]   # « annule-moi », « arrête-le »
    if any(p in MOTS_ANNULE for p in morceaux) and (not strict or all(w in AVANT_LANCER | MOTS_ANNULE for w in avant)):
        return ("annule", None)
    fin_apres = re.match(r"^[\s,.]*(?:est\s+)?(?:termin|fini|fin\b|clos)", apres, re.IGNORECASE)
    fin_avant = any(p in MOTS_FIN - {"du", "au", "la"} for p in morceaux)
    if (fin_avant and (not strict or all(w in AVANT_LANCER | MOTS_FIN for w in avant))) \
            or (fin_apres and (not strict or all(w in AVANT_LANCER for w in avant))):
        return ("fin", None)
    if strict and not all(w in AVANT_LANCER for w in avant):
        return None   # « c'est quoi un sondage ? » : une vraie question pour l'IA
    return ("lancer", analyser(apres))


def texte_liste(choix: list[str]) -> str:
    return choix[0] if len(choix) == 1 else ", ".join(choix[:-1]) + ", ou " + choix[-1]


def texte_duree(s: int) -> str:
    m, r = divmod(int(s), 60)
    if not m:
        return f"{r} secondes"
    t = f"{m} minute{'s' if m > 1 else ''}"
    return t + (f" {r}" if r else "")


def resultat(choix: list[dict]) -> str:
    """Phrase de Dantekos à la fin : gagnant et pourcentage, égalité ou aucun vote."""
    total = sum(int(c.get("votes") or 0) for c in choix)
    if not total:
        return "Fin du sondage : personne n'a voté."
    haut = max(int(c.get("votes") or 0) for c in choix)
    gagnants = [c["titre"] for c in choix if int(c.get("votes") or 0) == haut]
    if len(gagnants) > 1:
        return f"Fin du sondage : égalité entre {texte_liste(gagnants).replace(', ou ', ' et ')}, avec {haut} vote{'s' if haut > 1 else ''} chacun."
    return f"Fin du sondage : {gagnants[0]}, avec {round(100 * haut / total)} % des votes."


ANNULE = "Sondage annulé."


def est_erreur(phrase: str) -> bool:
    """Erreur (réponse dans le chat pour !sondage) ou succès (dit par Dantekos : annonce, « Sondage annulé. », ou rien
    quand le résultat arrive par le suivi des votes)."""
    return bool(phrase) and phrase != ANNULE and not phrase.startswith("Sondage !")


class Sondages:
    def __init__(self, bot):
        self.bot = bot
        self.actuel: dict | None = None      # {id, question, choix: [{id, titre, votes}], fin, etat}
        self._suivi: asyncio.Task | None = None
        self._taches: set[asyncio.Task] = set()
        self._annule_demande = False

    # --- Twitch ---

    def _headers(self):
        token = (self.bot.token_store.get("streamer") or {}).get("access_token")
        return {"Authorization": f"Bearer {token}", "Client-Id": self.bot.config.twitch_client_id,
                "Content-Type": "application/json"} if token else None

    def _refus(self, quoi: str, status: int, data) -> str:
        if status in (401, 403):
            from dantek_bot_twitch.modules import ban_partage
            LOGGER.warning("%s : HTTP %s %s. Il manque sans doute l'autorisation channel:manage:polls au jeton "
                           "streamer : ouvrir %s connecté avec le compte de la chaîne.", quoi, status, str(data)[:150],
                           ban_partage.lien_autorisation())
            return "je n'ai pas encore le droit de lancer des sondages (autorisation Twitch à refaire)"
        LOGGER.warning("%s : HTTP %s %s", quoi, status, str(data)[:200])
        message = (data or {}).get("message", "") if isinstance(data, dict) else ""
        return f"Twitch a refusé le sondage ({message or status})"

    async def _requete(self, methode: str, **kw) -> tuple[int, dict]:
        h = self._headers()
        if not h:
            return 401, {"message": "pas de jeton streamer"}
        async with aiohttp.ClientSession() as s:
            async with s.request(methode, HELIX, headers=h, timeout=aiohttp.ClientTimeout(total=10), **kw) as r:
                try:
                    data = await r.json(content_type=None)
                except Exception:
                    data = {}
                return r.status, data or {}

    # --- Actions (commande et oral) ---

    async def lancer(self, d: Demande) -> str:
        """Lance le sondage ; renvoie la phrase à dire (annonce ou erreur)."""
        if d.erreur:
            return f"Je n'ai pas compris le sondage : {d.erreur}."
        if self.actuel and self.actuel.get("etat") == "en_cours":
            return "Un sondage est déjà en cours : dis « fin du sondage » ou « annule le sondage » avant."
        corps = {"broadcaster_id": str(self.bot.config.owner_id), "title": d.question,
                 "choices": [{"title": c} for c in d.choix], "duration": d.duree}
        try:
            status, data = await self._requete("POST", json=corps)
        except Exception as exc:
            LOGGER.warning("Sondage : Twitch injoignable (%s)", exc)
            return "Je n'arrive pas à joindre Twitch pour le sondage."
        if status != 200 or not data.get("data"):
            return self._refus("Sondage", status, data).capitalize() + "."
        p = data["data"][0]
        self.actuel = {"id": p["id"], "question": p.get("title", d.question), "etat": "en_cours",
                       "duree": int(p.get("duration") or d.duree), "fin": time.time() + int(p.get("duration") or d.duree),
                       "choix": [{"id": c.get("id"), "titre": c.get("title"), "votes": 0} for c in p.get("choices", [])]}
        self._annule_demande = False
        LOGGER.info("Sondage lancé : %s %s (%s s)", d.question, d.choix, d.duree)
        self._overlay()
        if self._suivi:
            self._suivi.cancel()
        self._suivi = asyncio.create_task(self._suivre(p["id"]))
        return f"Sondage ! {d.question} {texte_liste(d.choix)}. Vous avez {texte_duree(d.duree)} pour voter."

    async def terminer(self, annuler: bool = False) -> str:
        if not self.actuel or self.actuel.get("etat") != "en_cours":
            return "Il n'y a pas de sondage en cours."
        self._annule_demande = annuler
        try:
            status, data = await self._requete("PATCH", json={"broadcaster_id": str(self.bot.config.owner_id),
                                                              "id": self.actuel["id"],
                                                              "status": "ARCHIVED" if annuler else "TERMINATED"})
        except Exception as exc:
            LOGGER.warning("Fin du sondage : Twitch injoignable (%s)", exc)
            return "Je n'arrive pas à joindre Twitch pour arrêter le sondage."
        if status != 200:
            return self._refus("Fin du sondage", status, data).capitalize() + "."
        if annuler:
            self._fini("annule")
            return ANNULE
        if data.get("data"):
            self._majs(data["data"][0])
        return ""   # le résultat est dit par le suivi

    # --- Suivi des votes ---

    def _majs(self, p: dict) -> None:
        if not self.actuel:
            return
        votes = {c.get("id"): int(c.get("votes") or 0) for c in p.get("choices", [])}
        for c in self.actuel["choix"]:
            c["votes"] = votes.get(c["id"], c["votes"])

    async def _suivre(self, id_: str) -> None:
        limite = (self.actuel or {}).get("fin", time.time()) + 90
        try:
            while self.actuel and self.actuel.get("id") == id_ and self.actuel.get("etat") == "en_cours":
                await asyncio.sleep(3)
                try:
                    status, data = await self._requete("GET", params={"broadcaster_id": str(self.bot.config.owner_id),
                                                                      "id": id_})
                except Exception as exc:
                    LOGGER.debug("Suivi du sondage : %s", exc)
                    continue
                if status != 200 or not data.get("data"):
                    if time.time() > limite:
                        self._fini("fini")
                    continue
                p = data["data"][0]
                self._majs(p)
                etat = p.get("status", "ACTIVE")
                if etat in ACTIFS and time.time() < limite:
                    self._overlay()
                    continue
                if etat == "ARCHIVED" and self._annule_demande:
                    return   # annulé : déjà traité par terminer()
                self._fini("fini")
                phrase = resultat(self.actuel["choix"])
                LOGGER.info("Sondage terminé : %s", phrase)
                await self.dire(phrase)
        except asyncio.CancelledError:
            pass

    def _fini(self, etat: str) -> None:
        if self.actuel:
            self.actuel["etat"] = etat
            self._overlay()

    def etat_overlay(self) -> dict | None:
        if not self.actuel:
            return None
        e = {k: v for k, v in self.actuel.items() if k != "fin"}
        e["reste"] = max(0, round(self.actuel["fin"] - time.time()))
        e["total"] = sum(c["votes"] for c in self.actuel["choix"])
        return e

    def _overlay(self) -> None:
        overlay = getattr(self.bot, "overlay", None)
        if overlay is not None and (e := self.etat_overlay()):
            overlay.diffuser("sondage", **e)

    async def dire(self, phrase: str) -> None:
        """Dantekos le dit à la voix (fenêtre « Dantekos parle ») ; sans voix, seulement dans le journal."""
        if not phrase:
            return
        oral = getattr(self.bot, "oral", None)
        if oral is not None:
            try:
                if await oral.parler(phrase, mode="sondage"):
                    return
            except Exception as exc:
                LOGGER.warning("Voix du sondage : %s", exc)
        LOGGER.info("Sondage (sans voix) : %s", phrase)

    def dire_en_fond(self, phrase: str) -> None:
        t = asyncio.create_task(self.dire(phrase))
        self._taches.add(t)
        t.add_done_callback(self._taches.discard)

    async def oral(self, texte: str, strict: bool = True) -> bool:
        """Demande orale de DanTek (voix/oral.py) : True si c'était un sondage (l'IA ne répond pas).
        strict=False pour la touche des commandes (Alt+C)."""
        a = analyser_oral(texte, strict)
        if a is None:
            return False
        action, demande = a
        LOGGER.info("Oral : sondage (%s) « %s »", action, texte)
        if action == "lancer":
            phrase = await self.lancer(demande)
        else:
            phrase = await self.terminer(annuler=action == "annule")
        await self.dire(phrase)
        return True

    def arreter(self) -> None:
        if self._suivi:
            self._suivi.cancel()
        for t in list(self._taches):
            t.cancel()
