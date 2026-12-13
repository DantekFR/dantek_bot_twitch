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
           "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16,
           "dix-sept": 17, "dix-huit": 18, "dix-neuf": 19, "vingt": 20, "vingt-cinq": 25, "trente": 30,
           "quarante": 40, "quarante-cinq": 45, "cinquante": 50}
_NB = "|".join(sorted(NOMBRES, key=len, reverse=True))   # « dix-sept » avant « dix »
RE_DUREE = re.compile(r"[,;.]?\s*\b(?:pendant|durant|sur|en|pour|durée(?:\s+de)?)\s+(\d+|" + _NB +
                      r")\s*(minutes?|mn|min|secondes?|sec|s)\b\.?", re.IGNORECASE)
RE_DUREE_SEULE = re.compile(r"(\d+|" + _NB + r")\s*(minutes?|mn|min|secondes?|sec|s)", re.IGNORECASE)
# durée dite à la fin, sans « pendant » : « … le dragon ou la forteresse, 3 minutes. » (pas « 5 minutes ou 10 minutes »,
# ni « maintenant ou dans 5 minutes », qui sont des choix)
RE_DUREE_FIN = re.compile(r"(?:[,;.]\s*|(?<!\bou)(?<!\bet)(?<!\bdans)(?<!\bde)\s+)\b(\d+|" + _NB +
                          r")\s*(minutes?|mn|min|secondes?|sec)\s*[.!]?\s*$", re.IGNORECASE)
# durées dites naturellement en fin de phrase : « pendant deux minutes et demie », « une minute trente », « 1 min 30 »,
# « pendant une demi-heure », « une heure », « vous avez 3 minutes (pour voter) »
RE_DUREE_PARLEE = re.compile(
    r"(?P<sep>[,;.]\s*|\s+)(?P<prep>(?:vous\s+avez|pendant|durant|sur|en|pour|durée(?:\s+de)?)\s+)?"
    r"(?:(?P<demi>une\s+demi-heure|une\s+demi\s+heure)|(?P<heure>(?:une|1)\s+heures?)|"
    r"(?P<n>\d+|" + _NB + r")\s*(?:minutes?|mn|min)\s*(?:(?P<demie>et\s+demie?)|(?P<s>\d+|" + _NB +
    r")(?:\s*(?:secondes?|sec|s))?)?)"
    r"(?:\s+pour\s+voter)?\s*[.!]?\s*$", re.IGNORECASE)
# durée dite juste après « sondage » : « lance un sondage de 3 minutes : … »
RE_DUREE_TETE = re.compile(r"^[\s,]*(?:de|d'une\s+durée\s+de)\s+(\d+|" + _NB + r")\s*(minutes?|mn|min|secondes?|sec)\b",
                           re.IGNORECASE)
# un dernier choix qui parle de durée sans qu'on l'ait comprise : erreur dite à DanTek, jamais un choix abîmé
RE_MOT_DUREE = re.compile(r"\b(?:minutes?|secondes?|heures?|min|mn|demi-heure)\b", re.IGNORECASE)
# pas de coupe sur la virgule d'un nombre (« 7,5 ou 8,5 ») ; « choix d'Autre_Viewer » n'est pas le choix « d »
RE_SEPARATEURS = re.compile(r"\s*(?:(?<!\d),(?!\d)|[;/]|\bou bien\b|\bou alors\b|\bou\b|\bsoit\b)\s*", re.IGNORECASE)
RE_NUMERO_CHOIX = re.compile(r"\b(?:choix|réponse)\s*(?:n°|numéro)?\s*(?:\d|un|une|deux|trois|quatre|cinq|[a-e])\b(?!['’])"
                             r"\s*:?", re.IGNORECASE)
MOT = re.compile(r"[\w'’-]+")
# Mots qui peuvent précéder « sondage » dans une demande orale (Whisper écrit « Dantekos » de plusieurs façons)
AVANT_LANCER = {"tekia", "tékia", "tekiya", "tékiya", "tekya", "tequia", "téquia", "tequila", "tékila", "tekila", "tikia", "tek", "tec", "ia", "dantekos", "dantecos", "dantekoss", "dante", "cos", "kos", "cosse", "lance", "lances", "lancer", "fais",
                "fait", "faire", "crée", "créé", "cree", "créer", "creer", "démarre", "demarre", "ouvre", "nouveau",
                "un", "le", "petit", "allez", "vas-y", "vas", "y", "ok", "okay", "bon", "alors", "on", "peux", "tu",
                "est-ce", "que", "hop", "go", "eh", "hé", "he", "dis", "moi", "nous", "s'il", "te", "plaît", "plait",
                "s'te", "stp", "lançons", "faisons", "et", "maintenant", "aller"}
MOTS_FIN = {"fin", "termine", "terminer", "arrête", "arrete", "arrêter", "arreter", "stop", "stoppe", "ferme", "fermer",
            "clôture", "cloture", "clôturer", "clos", "finis", "finir", "du", "au", "la"}
MOTS_ANNULE = {"annule", "annuler", "supprime", "supprimer", "retire", "retirer", "efface", "effacer"}
# Alt+C n'agit que sur une phrase sûre, sinon « doute » : rien n'est fait (contre-vérification du 06/12)
APPEL_CMD = AVANT_LANCER | {"je", "j", "voudrais", "veux", "aimerais", "ce", "cette", "notre"}
POLITESSE = {"s'il", "te", "plaît", "plait", "stp", "svp", "maintenant", "tout", "de", "suite", "dantekos", "dantecos", "tekia", "tékia", "tequia", "tequila",
             "merci", "là"}
CONTRE_ORDRE = re.compile(r"\b(?:annule[rz]?|laisse\s+tomber|attends|attendez|oublie|euh\s*,?\s*non|non\s*,?\s*pas)\b",
                          re.IGNORECASE)
RE_DUREE_CHOIX = re.compile(r"\b(\d+|" + _NB + r")\s*(minutes?|mn|min|secondes?|sec)\b", re.IGNORECASE)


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


def _nombre(mot: str) -> int:
    return int(mot) if mot.isdigit() else NOMBRES[mot.lower()]


def _secondes(p: re.Match) -> int:
    """Durée lue par RE_DUREE_PARLEE, en secondes (15 à 1800, limites de Twitch)."""
    if p.group("demi") or p.group("heure"):
        return 1800
    s = _nombre(p.group("n")) * 60 + (30 if p.group("demie") else 0)
    if p.group("s"):
        s += _nombre(p.group("s"))
    return max(15, min(1800, s))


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


RE_OU_DANS_PHRASE = re.compile(r"\bou(?:\s+bien|\s+alors)?\b", re.IGNORECASE)


def choix_dans_phrase(phrase: str) -> list[str]:
    """« A ou B » n'importe où dans la phrase (08/12 : « Sondage. Je tape à droite ou à gauche. » refusé, faute de « ? »
    avant les choix) : le dernier « ou » de la phrase ; à droite, les mots jusqu'à la ponctuation ; à gauche, autant de
    mots, et les choix d'avant séparés par des virgules (« le dragon, la forteresse ou le volcan »)."""
    t = phrase.strip().rstrip("?!. ")
    ous = list(RE_OU_DANS_PHRASE.finditer(t))
    if not ous:
        return []
    o = ous[-1]
    droite = re.split(r"[,;:?!.]", t[o.end():], maxsplit=1)[0].split()
    if not droite or len(droite) > 6:
        return []
    avant = t[:o.start()].rstrip(" ,")
    morceaux = [m.strip() for m in re.split(r"(?<!\d),(?!\d)", avant)]
    dernier = morceaux[-1].split()
    n = len(droite)
    choix = [" ".join(dernier[-n:]) if len(dernier) >= n else " ".join(dernier)]
    # choix d'avant, séparés par des virgules et de même longueur (± 1 mot)
    articles = {"le", "la", "les", "l", "un", "une", "des", "du", "au", "aux", "à", "en"}
    for m in reversed(morceaux[:-1]):
        mots = m.split()
        if mots and abs(len(mots) - n) <= 1 and len(morceaux) >= 3:
            choix.insert(0, m)
            continue
        # « on attaque le dragon, la forteresse ou le volcan » : la fin du début de phrase, si elle commence par un
        # article comme les autres choix (pas « je tape sur quelle plateforme, gauche ou droite »)
        queue = mots[-n:] if len(mots) > n else []
        if queue and re.split(r"['’]", queue[0].lower())[0] in articles \
                and re.split(r"['’]", droite[0].lower())[0] in articles:
            choix.insert(0, " ".join(queue))
        break
    choix.append(" ".join(droite))
    choix = [_propre(c) for c in choix if _propre(c)]
    return choix if len(choix) >= 2 and len({c.lower() for c in choix}) == len(choix) else []


def resume(d: "Demande") -> str:
    """Ce que le bot a compris, pour le panneau privé de DanTek (/overlay/tekia)."""
    if d.erreur:
        return f"Sondage pas lancé : {d.erreur}" + (f" (question : « {d.question} »)" if d.question else "")
    return f"Sondage « {d.question} » : " + " / ".join(d.choix) + f" — {texte_duree(d.duree)}"


def analyser(texte: str, duree: int | None = None) -> Demande:
    """Question, choix et durée d'un sondage écrit (« … ? A | B | 3 min ») ou dit (« … ? A ou B, pendant 3 minutes »)."""
    d = Demande(duree=duree or duree_defaut())
    t = " ".join((texte or "").replace("’", "'").split())
    if (h := RE_DUREE_TETE.match(t)):
        d.duree = max(15, min(1800, _nombre(h.group(1)) * (60 if h.group(2).lower().startswith("m") else 1)))
        t = t[h.end():].strip()
    q = t.find("?")
    p = RE_DUREE_PARLEE.search(t) if "|" not in t else None
    pris = bool(p and p.start() > q and (p.group("prep") or (re.search(r"[,;.]", p.group("sep")) and (
        p.group("demi") or p.group("heure") or p.group("demie") or p.group("s")))))
    m = None
    if pris:
        d.duree = _secondes(p)
        t = t[:p.start()].strip()
    else:
        # une durée dite dans la question (« je finis le jeu en 30 minutes ? ») reste dans la question
        m = next((x for x in RE_DUREE.finditer(t) if q < 0 or x.start() > q or not t[:x.start()].strip(" :,.")), None)
    if not pris and not m and "|" not in t:
        f = RE_DUREE_FIN.search(t)
        # « 5 minutes, 10 minutes, 15 minutes » : la dernière est un choix comme les autres, pas la durée
        if f and not RE_DUREE_CHOIX.search(t[q + 1 if q >= 0 else 0:f.start()]):
            m = f
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NOMBRES[m.group(1).lower()]
        d.duree = max(15, min(1800, n * 60 if m.group(2).lower().startswith("m") else n))
        t = (t[:m.start()] + " " + t[m.end():]).strip()
    brut = t
    t = re.sub(r"^[\s:,.\-–]+", "", t)
    t = re.sub(r"^(?:la question|question)\s*:?\s+", "", t, flags=re.IGNORECASE)
    if t == brut:   # « sondage sur le boss » oui ; « sondage : pour qui on vote ? » garde son « pour »
        t = re.sub(r"^(?:sur|pour savoir|pour|à propos de|concernant)\s*:?\s+", "", t, flags=re.IGNORECASE)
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
        # « choix » / « réponse » ne coupent que suivis de « : » ou « sont » (« le choix du boss : … »)
        elif (m := re.search(r"\s(?:entre\s|(?:les\s+)?choix\s+sont\s*:?\s*|(?:les\s+)?choix\s*:\s*|"
                             r"(?:les\s+)?réponses?\s+(?:sont|possibles)\s*:?\s*|(?:les\s+)?réponses?\s*:\s*)",
                             t, re.IGNORECASE)):
            question, reste = t[:m.start()], t[m.end():]
            et_aussi = m.group(0).strip().lower().startswith("entre")
        elif ":" in t:
            question, reste = t.rsplit(":", 1)
        elif re.search(r"[,.]", t):
            question, reste = re.split(r"[,.]", t, maxsplit=1)
        else:
            question, reste = t, ""
        choix = decouper_choix(reste, et_aussi)
        # « …, pendant trois quarts d'heure » : durée pas comprise, on le dit plutôt que d'en faire un choix
        if len(choix) >= 2 and RE_MOT_DUREE.search(choix[-1]) \
                and not any(RE_MOT_DUREE.search(c) for c in choix[:-1]) \
                and re.match(r"(?:(?:vous\s+avez|pendant|durant|sur|en|pour|dur[ée]e)\b|(?:\d+|(?:" + _NB + r"))\s*"
                             r"(?:minutes?|secondes?|heures?|min|mn|sec|quarts?|demi))", choix[-1], re.IGNORECASE):
            d.erreur = f"je n'ai pas compris la durée « {choix[-1]} »"
            return d
    question = _propre(question)
    if not question:
        d.erreur = "il manque la question"
        return d
    if not question.endswith("?"):
        question = _couper(question, TITRE_MAX - 2) + " ?"
    d.question = _couper(question, TITRE_MAX)
    if "|" not in t and "?" not in t:
        # pas de « ? » : la phrase entière est la question si elle porte plus de choix (« … le dragon, la forteresse ou
        # le volcan » : la virgule ne sépare pas la question des choix)
        tous = choix_dans_phrase(t)
        if len(tous) > len(choix):
            question, choix = t, tous
    if len(choix) < 2 and "|" not in t:
        choix = choix_dans_phrase(question)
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

    Seule une phrase sûre agit (_action_sure) : avant « sondage », des mots d'appel et le verbe ; pour fin / annule, rien
    d'autre que de la politesse après, et pas de « ? » ; pour lancer, pas de contre-ordre ni de « sondage d'hier ».
    strict (Alt+B, la touche des questions à l'IA) : sinon None, la phrase va à l'IA (« c'est quoi un sondage ? »).
    Non strict (Alt+C, la touche des commandes) : « je voudrais un sondage : … » est aussi accepté ; sinon ("doute", None) :
    rien n'est fait et Dantekos dit qu'il n'a pas compris (« ne termine pas le sondage », « le sondage finit quand ? »,
    « envoie le Discord et lance un sondage … ») ; une correction pour l'IA renvoie None."""
    t = " ".join((texte or "").replace("’", "'").split())
    m = re.search(r"\bsondages?\b", t, re.IGNORECASE)
    if not m:
        return None
    avant = [w.lower() for w in MOT.findall(t[:m.start()])]
    apres = t[m.end():].strip()
    morceaux = [p for w in avant for p in w.split("-") if p]   # « annule-moi », « arrête-le »
    if not strict:
        return _analyser_commande(t, avant, morceaux, apres)
    if len(avant) > 9:
        return None
    # Alt+B : tout ce qui n'est pas une phrase sûre reste une question pour l'IA (None)
    a = _action_sure(t, avant, morceaux, apres, AVANT_LANCER)
    return None if a == "doute" else a


def _seulement(mots, permis) -> bool:
    return all(w in permis or all(p in permis for p in w.split("-") if p) for w in mots)


def _action_sure(t: str, avant: list[str], morceaux: list[str], apres: str, permis: set[str]):
    """Phrase sûre -> ("lancer", demande), ("fin", None), ("annule", None) ; sinon "doute" (rien n'est fait).

    Sûre : avant « sondage », seulement des mots d'appel et le verbe ; pour fin / annule, après « sondage » seulement de
    la politesse, et pas de « ? » ; pour lancer, pas de contre-ordre (« … non, attends, annule »), pas de « sondage
    d'hier »."""
    if not _seulement(avant, permis | MOTS_FIN | MOTS_ANNULE):
        return "doute"                    # « ne termine pas le sondage », « t'as vu le sondage d'hier ? »
    reste = [w.lower() for w in MOT.findall(apres)]
    question = t.rstrip().endswith("?")
    if any(p in MOTS_ANNULE for p in morceaux):
        return ("annule", None) if _seulement(reste, POLITESSE) and not question else "doute"
    if any(p in MOTS_FIN - {"du", "au", "la"} for p in morceaux):
        return ("fin", None) if _seulement(reste, POLITESSE) and not question else "doute"
    if re.fullmatch(r"[\s,.]*(?:est\s+)?(?:termin[ée]e?|finie?|clos)[\s.!]*", apres, re.IGNORECASE):
        return ("fin", None)              # « sondage terminé »
    if not _seulement(avant, permis):
        return "doute"                    # « la fin du sondage », « du sondage » sans verbe de fin
    if re.match(r"^[\s,.]*(?:est\s+)?(?:termin|fini|fin\b|clos)", apres, re.IGNORECASE) or CONTRE_ORDRE.search(apres):
        return "doute"                    # « le sondage finit quand ? », « … non, attends, annule »
    if re.match(r"(?:d'|de\s|du\s|des\s)(?!\s*(?:\d|(?:" + _NB + r")\b))", apres, re.IGNORECASE):
        return "doute"                    # « le sondage d'hier », « sondage du jour » (pas « sondage de 3 minutes »)
    return ("lancer", analyser(apres))


def _analyser_commande(t: str, avant: list[str], morceaux: list[str], apres: str):
    """Alt+C : phrase sûre, sinon ("doute", None) ; une correction de l'IA n'est pas un sondage (None)."""
    from dantek_bot_twitch.voix import commandes_orales as co
    if co.est_correction(t):
        return None                       # « correction : … le sondage … » : voix/commandes_orales.py l'enregistre
    if len(avant) > 9:
        return ("doute", None)
    a = _action_sure(t, avant, morceaux, apres, APPEL_CMD)
    return ("doute", None) if a == "doute" else a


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

    async def oral(self, texte: str, strict: bool = True) -> str:
        """Demande orale de DanTek (voix/oral.py) : "lancer", "fin" ou "annule" si c'était un sondage (l'IA ne répond
        pas) ; "" sinon. strict=False pour la touche des commandes (Alt+C), qui peut aussi renvoyer "doute" : la phrase
        parle de sondage sans être sûre, rien n'est fait (ni sondage ni autre commande) et voix/oral.py dit « pas
        compris »."""
        a = analyser_oral(texte, strict)
        if a is None:
            return ""
        action, demande = a
        LOGGER.info("Oral : sondage (%s) « %s »", action, texte)
        overlay = getattr(self.bot, "overlay", None)
        if overlay is not None and hasattr(overlay, "tekia"):  # panneau privé : ce que le bot a compris
            if action == "lancer" and demande is not None:
                overlay.tekia("compris", resume(demande), ko=bool(demande.erreur))
            elif action in ("fin", "annule"):
                overlay.tekia("compris", "Sondage terminé" if action == "fin" else "Sondage annulé")
            elif action == "doute":
                overlay.tekia("compris", "Sondage : phrase pas sûre, rien n'est fait", ko=True)
        if action == "doute":
            return action
        if action == "lancer":
            phrase = await self.lancer(demande)
        else:
            phrase = await self.terminer(annuler=action == "annule")
        await self.dire(phrase)
        return action

    def arreter(self) -> None:
        if self._suivi:
            self._suivi.cancel()
        for t in list(self._taches):
            t.cancel()
