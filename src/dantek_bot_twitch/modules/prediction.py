"""Prédictions Twitch (paris en points de chaîne) lancées par DanTek ou un modo : !prediction ou à la voix (Alt+C).
Demande du 07/12/2026 au soir (« il faut créer une commande… de prédiction, comme le sondage »), mise en place le 13/12.

Ce sont les vraies prédictions de Twitch : les viewers misent leurs points de chaîne dans l'interface de Twitch.
- POST /predictions ouvre les paris (2 à 10 issues, 30 s à 30 min) ; Twitch les ferme seul à la fin du temps.
- PATCH /predictions : LOCKED ferme les paris plus tôt, RESOLVED donne la bonne issue (les gagnants se partagent les
  points), CANCELED annule (tout le monde récupère ses points).
- Il faut le scope channel:manage:predictions sur le jeton « streamer » (lien dans le journal si Twitch refuse).
- Tekia annonce les paris à la voix, dit quand ils sont fermés, puis le résultat.

Voix (Alt+C, touche des commandes, jamais envoyée à l'IA) :
  « prédiction : DanTek bat le boss ? Oui ou non, 2 minutes »   (sans choix : Oui / Non ; sans durée : PREDICTION_DUREE)
  « ferme les paris »                       « résultat : oui » (aussi « gagnant : … », « prédiction gagnée : … »)
  « annule la prédiction »                  (« le premier », « le deuxième »… marchent aussi pour le résultat)
Chat : !prediction Question ? | choix 1 | choix 2 | 2 min ; !prediction ferme ; !prediction resultat oui ;
       !prediction annule  (streamer et modos)
Réglages (.env) : PREDICTIONS=0 coupe tout ; PREDICTION_DUREE=120 (secondes, de 30 à 1800).
"""

import asyncio
import logging
import os
import re
import time

import aiohttp

from dantek_bot_twitch.modules import sondage

LOGGER = logging.getLogger("Prediction")
HELIX = "https://api.twitch.tv/helix/predictions"
SCOPES = ("channel:manage:predictions",)
TITRE_MAX, ISSUE_MAX, NB_MAX = 45, 25, 10          # limites de Twitch
OUI_NON = ["Oui", "Non"]

RE_PREDICTION = re.compile(r"\bpr[ée]dictions?\b", re.IGNORECASE)
APPEL = sondage.APPEL_CMD | {"la", "une", "nouvelle", "ma"}
MOTS_ANNULE = sondage.MOTS_ANNULE | {"rembourse", "rembourser"}
MOTS_FERME = {"ferme", "fermer", "fermez", "clos", "clôture", "cloture", "bloque", "bloquer", "verrouille", "stop",
              "fin", "arrête", "arrete", "termine"}
# « résultat : oui », « gagnant : le dragon », « prédiction gagnée : oui », « résultat de la prédiction, c'est non »
RE_RESULTAT = re.compile(
    r"^\W*(?:(?:" + "|".join(sorted(sondage.AVANT_LANCER | {"tekia"}, key=len, reverse=True)) + r")\W+)*"
    r"(?:r[ée]sultats?|gagnants?|vainqueurs?|(?:la\s+)?pr[ée]diction\s+(?:est\s+)?gagn[ée]e?(?:\s+par)?)"
    r"(?:\s+(?:de|du)\s+(?:la\s+)?(?:pr[ée]diction|paris?))?\s*[:,.\-]?\s*(?:c'est\s+)?(?P<issue>.+)$",
    re.IGNORECASE)
RE_FERME_PARIS = re.compile(r"\b(?:ferme|fermez|fermer|cl[ôo]ture|bloque|verrouille|fin\s+des|stop\s+aux|arr[êe]te)\s+"
                            r"(?:les\s+)?paris\b", re.IGNORECASE)
RANGS = {"premier": 0, "premiere": 0, "1": 0, "un": 0, "deuxieme": 1, "second": 1, "seconde": 1, "2": 1, "deux": 1,
         "troisieme": 2, "3": 2, "trois": 2, "quatrieme": 3, "4": 3, "quatre": 3, "cinquieme": 4, "5": 4, "cinq": 4}


def actif() -> bool:
    return os.getenv("PREDICTIONS", "1") != "0"


def duree_defaut() -> int:
    v = os.getenv("PREDICTION_DUREE", "120").strip()
    return max(30, min(1800, int(v) if v.isdigit() else 120))


def analyser(texte: str) -> sondage.Demande:
    """Question, issues et durée, lues comme un sondage ; sans issues : Oui / Non. Limites des prédictions."""
    d = sondage.analyser(texte, duree_defaut())
    if d.erreur and d.question and "deux choix" in d.erreur:
        d.erreur, d.choix = "", list(OUI_NON)
    if d.erreur:
        return d
    d.duree = max(30, min(1800, d.duree))
    q = d.question.rstrip(" ?")
    d.question = sondage._couper(q, TITRE_MAX - 2) + " ?"
    d.choix = [sondage._couper(c, ISSUE_MAX) for c in d.choix][:NB_MAX]
    return d


def _plat(texte: str) -> str:
    from dantek_bot_twitch.voix.commandes_orales import a_plat
    return a_plat(texte)


def trouver_issue(dit: str, issues: list[str]) -> int | None:
    """Indice de l'issue dite (« oui », « le dragon », « le premier ») ; None si aucune ou plusieurs."""
    d = _plat(dit)
    d = re.sub(r"^(?:c est|cest|c|le|la|les|l)\s+", "", d)
    d = re.sub(r"\s+(?:qui\s+)?(?:gagne|a\s+gagne|l\s+emporte|merci|stp|svp|s\s+il\s+te\s+plait)$", "", d).strip()
    plats = [_plat(i) for i in issues]
    if d in plats:
        return plats.index(d)
    mots = d.split()
    if mots and mots[0] in RANGS and len(mots) <= 2 and RANGS[mots[0]] < len(issues):
        return RANGS[mots[0]]
    proches = [k for k, p in enumerate(plats) if p and (p in d.split() or (len(d) >= 3 and (d in p or p in d)))]
    return proches[0] if len(proches) == 1 else None


def analyser_oral(texte: str, en_attente: bool) -> tuple[str, str] | None:
    """Phrase dite avec Alt+C : ("lancer", reste), ("ferme", ""), ("resultat", issue), ("annule", ""), ("doute", "") ;
    None si ce n'est pas une prédiction. « résultat : … » sans le mot prédiction ne compte que si des paris attendent
    leur résultat (en_attente)."""
    t = " ".join((texte or "").replace("’", "'").split())
    m = RE_PREDICTION.search(t)
    r = RE_RESULTAT.match(t)
    if (r and (m or en_attente) and not sondage.CONTRE_ORDRE.search(r.group("issue"))
            and not re.search(r"\bsondages?\b", t, re.IGNORECASE)):
        return "resultat", r.group("issue").strip(" .!")
    if RE_FERME_PARIS.search(t) and (en_attente or m):
        return "ferme", ""
    if not m:
        return None
    avant = [w.lower() for w in sondage.MOT.findall(t[:m.start()])]
    morceaux = [p for w in avant for p in w.split("-") if p]
    apres = t[m.end():].strip()
    reste = [w.lower() for w in sondage.MOT.findall(apres)]
    question = t.rstrip().endswith("?")
    if not sondage._seulement(avant, APPEL | MOTS_ANNULE | MOTS_FERME | {"du", "de", "des", "les", "paris"}):
        return "doute", ""                 # « ne lance pas de prédiction », « t'as vu la prédiction ? »
    if any(p in MOTS_ANNULE for p in morceaux):
        return ("annule", "") if sondage._seulement(reste, sondage.POLITESSE) and not question else ("doute", "")
    if any(p in MOTS_FERME for p in morceaux):
        return ("ferme", "") if sondage._seulement(reste, sondage.POLITESSE) and not question else ("doute", "")
    if not sondage._seulement(avant, APPEL):
        return "doute", ""
    if not apres.strip(" :,.") or sondage.CONTRE_ORDRE.search(apres):
        return "doute", ""                 # « prédiction » seul, « … non, attends, annule »
    return "lancer", apres


def _points(n: int) -> str:
    return f"{n:,}".replace(",", " ") + (" point" if n == 1 else " points")


class Predictions:
    def __init__(self, bot):
        self.bot = bot
        self.actuel: dict | None = None   # {id, question, issues: [{id, titre, parieurs, points}], etat, fin}
        self._suivi: asyncio.Task | None = None
        self._taches: set[asyncio.Task] = set()

    # --- Twitch ---

    def _headers(self):
        token = (self.bot.token_store.get("streamer") or {}).get("access_token")
        return {"Authorization": f"Bearer {token}", "Client-Id": self.bot.config.twitch_client_id,
                "Content-Type": "application/json"} if token else None

    def _refus(self, quoi: str, status: int, data) -> str:
        if status in (401, 403):
            from dantek_bot_twitch.modules import ban_partage
            LOGGER.warning("%s : HTTP %s %s. Il manque sans doute l'autorisation channel:manage:predictions au jeton "
                           "streamer : ouvrir %s connecté avec le compte de la chaîne.", quoi, status,
                           str(data)[:150], ban_partage.lien_autorisation())
            return "Je n'ai pas encore le droit de lancer des prédictions : il faut refaire l'autorisation Twitch du bot."
        LOGGER.warning("%s : HTTP %s %s", quoi, status, str(data)[:200])
        message = (data or {}).get("message", "") if isinstance(data, dict) else ""
        return f"Twitch a refusé la prédiction ({message or status})."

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

    def _garder(self, p: dict) -> None:
        etats = {"ACTIVE": "ouverte", "LOCKED": "fermee", "RESOLVED": "resolue", "CANCELED": "annulee"}
        self.actuel = {"id": p["id"], "question": p.get("title", ""),
                       "etat": etats.get(p.get("status", "ACTIVE"), "ouverte"),
                       "fin": (self.actuel or {}).get("fin", time.time() + int(p.get("prediction_window") or 0)),
                       "issues": [{"id": o.get("id"), "titre": o.get("title"), "parieurs": int(o.get("users") or 0),
                                   "points": int(o.get("channel_points") or 0)} for o in p.get("outcomes", [])]}

    def en_attente(self) -> bool:
        """Des paris ouverts ou fermés qui attendent leur résultat."""
        return bool(self.actuel and self.actuel["etat"] in ("ouverte", "fermee"))

    # --- Actions (commande et voix) ---

    async def lancer(self, d: sondage.Demande) -> str:
        if d.erreur:
            return f"Je n'ai pas compris la prédiction : {d.erreur}."
        if self.en_attente():
            return "Une prédiction attend déjà son résultat : dis « résultat : … » ou « annule la prédiction » avant."
        corps = {"broadcaster_id": str(self.bot.config.owner_id), "title": d.question,
                 "outcomes": [{"title": c} for c in d.choix], "prediction_window": d.duree}
        try:
            status, data = await self._requete("POST", json=corps)
        except Exception as exc:
            LOGGER.warning("Prédiction : Twitch injoignable (%s)", exc)
            return "Je n'arrive pas à joindre Twitch pour la prédiction."
        if status != 200 or not data.get("data"):
            return self._refus("Prédiction", status, data)
        self.actuel = None
        self._garder(data["data"][0])
        self.actuel["fin"] = time.time() + d.duree
        LOGGER.info("Prédiction lancée : %s %s (%s s)", d.question, d.choix, d.duree)
        if self._suivi:
            self._suivi.cancel()
        self._suivi = asyncio.create_task(self._suivre(self.actuel["id"]))
        return (f"Prédiction ! {d.question} {sondage.texte_liste(d.choix)}. Vous avez {sondage.texte_duree(d.duree)} "
                f"pour miser vos points.")

    async def _patch(self, quoi: str, **corps) -> tuple[bool, str]:
        try:
            status, data = await self._requete("PATCH", json={"broadcaster_id": str(self.bot.config.owner_id),
                                                              "id": self.actuel["id"], **corps})
        except Exception as exc:
            LOGGER.warning("%s : Twitch injoignable (%s)", quoi, exc)
            return False, "Je n'arrive pas à joindre Twitch pour la prédiction."
        if status != 200 or not data.get("data"):
            return False, self._refus(quoi, status, data)
        self._garder(data["data"][0])
        return True, ""

    async def fermer(self) -> str:
        if not self.actuel or self.actuel["etat"] != "ouverte":
            return "Il n'y a pas de paris ouverts." if not self.en_attente() else "Les paris sont déjà fermés."
        ok, erreur = await self._patch("Fermeture des paris", status="LOCKED")
        return self._phrase_fermee() if ok else erreur

    def _phrase_fermee(self) -> str:
        parts = [f"{i['titre']} : {i['parieurs']}" for i in self.actuel["issues"]]
        return "Les paris sont fermés ! " + ", ".join(parts) + ". Résultat quand on saura."

    async def resoudre(self, dit: str) -> str:
        if not self.en_attente():
            return "Il n'y a pas de prédiction qui attend son résultat."
        titres = [i["titre"] for i in self.actuel["issues"]]
        k = trouver_issue(dit, titres)
        if k is None:
            return f"Je n'ai pas trouvé le choix « {dit} ». Les choix : {sondage.texte_liste(titres)}."
        gagnant = self.actuel["issues"][k]
        ok, erreur = await self._patch("Résultat de la prédiction", status="RESOLVED", winning_outcome_id=gagnant["id"])
        if not ok:
            return erreur
        if self._suivi:
            self._suivi.cancel()
        gagnant = next((i for i in self.actuel["issues"] if i["id"] == gagnant["id"]), gagnant)
        total = sum(i["points"] for i in self.actuel["issues"])
        LOGGER.info("Prédiction résolue : %s (%s parieurs gagnants, %s points)", gagnant["titre"], gagnant["parieurs"],
                    total)
        if not gagnant["parieurs"]:
            return f"Résultat : {gagnant['titre']} ! Personne n'avait misé dessus."
        n = gagnant["parieurs"]
        return (f"Résultat : {gagnant['titre']} ! {n} parieur{'s' if n > 1 else ''} gagnant{'s' if n > 1 else ''} "
                f"se partage{'nt' if n > 1 else ''} {_points(total)}.")

    async def annuler(self) -> str:
        if not self.en_attente():
            return "Il n'y a pas de prédiction en cours."
        ok, erreur = await self._patch("Annulation de la prédiction", status="CANCELED")
        if not ok:
            return erreur
        if self._suivi:
            self._suivi.cancel()
        LOGGER.info("Prédiction annulée.")
        return ANNULEE

    # --- Suivi : Twitch ferme les paris seul à la fin du temps ---

    async def _suivre(self, id_: str) -> None:
        try:
            while self.actuel and self.actuel["id"] == id_ and self.actuel["etat"] == "ouverte":
                await asyncio.sleep(5 if time.time() < self.actuel["fin"] else 3)
                try:
                    status, data = await self._requete("GET", params={"broadcaster_id": str(self.bot.config.owner_id),
                                                                      "id": id_})
                except Exception as exc:
                    LOGGER.debug("Suivi de la prédiction : %s", exc)
                    continue
                if status != 200 or not data.get("data") or not self.actuel or self.actuel["id"] != id_:
                    continue
                avant = self.actuel["etat"]
                self._garder(data["data"][0])
                if avant == "ouverte" and self.actuel["etat"] == "fermee":
                    LOGGER.info("Paris fermés : %s", self.actuel["issues"])
                    await self.dire(self._phrase_fermee())
        except asyncio.CancelledError:
            pass

    # --- Voix ---

    async def dire(self, phrase: str) -> None:
        if not phrase:
            return
        oral = getattr(self.bot, "oral", None)
        if oral is not None:
            try:
                if await oral.parler(phrase, mode="sondage"):
                    return
            except Exception as exc:
                LOGGER.warning("Voix de la prédiction : %s", exc)
        LOGGER.info("Prédiction (sans voix) : %s", phrase)

    def dire_en_fond(self, phrase: str) -> None:
        t = asyncio.create_task(self.dire(phrase))
        self._taches.add(t)
        t.add_done_callback(self._taches.discard)

    def _panneau(self, texte: str, ko: bool = False) -> None:
        overlay = getattr(self.bot, "overlay", None)
        if overlay is not None and hasattr(overlay, "tekia"):   # panneau privé de DanTek : ce que le bot a compris
            overlay.tekia("compris", texte, ko=ko)

    async def oral(self, texte: str) -> str:
        """Alt+C : "lancer", "ferme", "resultat", "annule" (fait, l'IA n'est pas appelée), "doute" (rien n'est fait,
        voix/oral.py dit « pas compris ») ou "" (pas une prédiction : les autres commandes sont essayées)."""
        a = analyser_oral(texte, self.en_attente())
        if a is None:
            return ""
        action, reste = a
        LOGGER.info("Oral : prédiction (%s) « %s »", action, texte)
        if action == "doute":
            self._panneau("Prédiction : phrase pas sûre, rien n'est fait", ko=True)
            return action
        if action == "lancer":
            d = analyser(reste)
            self._panneau(("Prédiction pas lancée : " + d.erreur) if d.erreur else
                          f"Prédiction « {d.question} » : " + " / ".join(d.choix) + f" — {sondage.texte_duree(d.duree)}",
                          ko=bool(d.erreur))
            phrase = await self.lancer(d)
        elif action == "ferme":
            self._panneau("Fermer les paris")
            phrase = await self.fermer()
        elif action == "resultat":
            self._panneau(f"Résultat de la prédiction : {reste}")
            phrase = await self.resoudre(reste)
        else:
            self._panneau("Annuler la prédiction")
            phrase = await self.annuler()
        await self.dire(phrase)
        return action

    def arreter(self) -> None:
        if self._suivi:
            self._suivi.cancel()
        for t in list(self._taches):
            t.cancel()


ANNULEE = "Prédiction annulée : tout le monde récupère ses points."


def est_erreur(phrase: str) -> bool:
    """Pour !prediction : une erreur est répondue dans le chat ; un succès est dit par Tekia."""
    return bool(phrase) and not phrase.startswith(("Prédiction !", "Les paris sont fermés", "Résultat :", ANNULEE))
