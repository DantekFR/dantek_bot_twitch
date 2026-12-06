"""Touche des commandes (Alt+C, 06/12) : toutes les commandes du chat marchent à la voix, sans IA.

La phrase entendue (STT) est comparée aux commandes du bot ; elle ne part jamais à l'IA.
  « discord », « love », « redonne l'argent », « planning », « les commandes », « raid »
        -> le même message que la commande du chat (!discord…), écrit dans le chat
  le nom d'une commande de viewer (« capitaine » pour !capitaine)
        -> son texte dans le chat (le streamer n'a pas de délai)
  « correction : <la bonne réponse> » (ou « corrige… », « la bonne réponse c'est… »)
        -> corrige la dernière réponse de l'IA (10 min), Dantekos dit « Noté, merci ! … »
  « accepte capitaine », « refuse la commande de <viewer> »
        -> valide ou refuse une commande de viewer en attente (le viewer est prévenu dans le chat comme d'habitude) ;
           « accepte » seul : Dantekos dit celles qui attendent
  « sondage : … », « fin du sondage », « annule le sondage » -> modules/sondage.py, vu avant (voix/oral.py)
Ce qui est pour les viewers part dans le chat ; ce qui est pour DanTek (accusé, erreur, liste d'attente) est dit par
Dantekos. Jamais les deux (pas de doublon entre le chat et la voix).

Reconnaissance : la phrase est mise à plat (minuscules, sans accents ni ponctuation), puis on y cherche le nom d'une
commande ou une de ses formes parlées (FORMES), mots collés compris (« redonne l'argent » = redonnelargent, « G G » =
gg). Si tout le reste n'est que des mots d'appel (« Dantekos », « envoie », « la commande », « dans le chat »,
« s'il te plaît »…), c'est sûr ; sinon la phrase ne doit contenir qu'une seule commande (« c'est quoi le planning de
la semaine ? »). Sans rien de tel, petite tolérance aux fautes de transcription pour les noms d'au moins 5 lettres
(« plannin », « capitain »). Deux commandes possibles, ou aucune : rien n'est fait (Dantekos dit qu'il n'a pas compris).
"""

import difflib
import logging
import re
import unicodedata
from dataclasses import dataclass
from types import SimpleNamespace

LOGGER = logging.getLogger("Oral")

# Commandes du bot (le nom est toujours reconnu) et leurs autres formes parlées, mises à plat (voir a_plat)
FORMES = {
    "discord": ["discorde", "discords", "disco", "serveur discord"],
    "love": ["lov"],
    "redonnelargent": ["redonne l argent", "redonnez l argent", "redonner l argent", "redonne moi l argent",
                       "redonne nous l argent", "rends l argent", "rend l argent", "rendez l argent", "rembourse",
                       "remboursez", "rembourser"],
    "planning": ["plannings", "planing", "programme", "prochain live", "prochains lives", "prochain stream",
                 "prochains streams", "horaires", "emploi du temps"],
    "commandes": ["commande", "liste des commandes"],
    "raid": ["raids", "raide", "red", "rede", "qui est en live", "qui est en ligne", "chaines en live",
             "streamers en live"],
}
# Mots qui peuvent entourer une commande sans rien changer (« Dantekos, envoie le lien du Discord dans le chat stp »)
MOTS_APPEL = set("""
dantekos dantecos dantekoss dantek dante kos cos cosse os
eh he hey ho oh ok okay bon alors allez hop go vas y
tu vous peux pouvez pourrais peut est ce que qu je j veux voudrais
lance lancer lances fais fait faire affiche afficher envoie envoies envoyer envoi mets met mettre donne donner
montre montrer balance balancer ecris ecrire poste poster tape taper colle coller dis dire rappelle rappeler
moi nous leur lui la le les l un une des du de d au aux a en
commande commandes point exclamation lien liens adresse
dans sur pour chat tchat viewer viewers
s il te plait stp svp merci please
""".split())
# Mots qui peuvent précéder « correction » / « accepte » / « refuse »
MOTS_AVANT = MOTS_APPEL | {"ai", "petite", "nouvelle", "voici", "voila", "c", "faut", "on", "non", "mais", "attention",
                           "erreur"}
FENETRE = 6            # une commande tient en 6 mots au plus (« redonne moi l argent »)
TOLERANCE = 0.84       # ressemblance minimale (difflib) pour une faute de transcription
TOLERANCE_MIN = 5      # … et seulement pour les noms d'au moins 5 lettres

RE_CORRECTION = re.compile(r"\b(?:corrections?|corrig(?:e|é|ée|er|ez|es)|(?:la\s+)?bonne\s+r[ée]ponse)\b",
                           re.IGNORECASE)
# « correction : ta réponse, la bonne réponse c'est … » -> « … »
RE_DEBUT_CORRECTION = re.compile(
    r"^[\W_]*(?:toi\b[\W_]*)?(?:(?:ta|la|cette)\s+(?:derni[èe]re\s+)?r[ée]ponse\b[\W_]*)?"
    r"(?:(?:la\s+)?bonne\s+r[ée]ponse\b[\W_]*)?(?:(?:c'est|c’est|c\s+est|est|était|etait)\b[\W_]*)?", re.IGNORECASE)
RE_VALIDATION = re.compile(r"\b(?:(?P<oui>accept(?:e|é|ée|er|es|ez)?|valid(?:e|é|ée|er|es|ez))|"
                           r"(?P<non>refus(?:e|é|ée|er|es|ez)|rejet(?:te|tes|tez|er|é|ée)|d[ée]clin(?:e|é|er|ez)))\b",
                           re.IGNORECASE)


@dataclass
class Demande:
    commande: str        # discord, love, redonnelargent, planning, commandes, raid, perso, correction, accepte, refuse
    argument: str = ""   # perso : nom de la commande ; correction : la bonne réponse ; accepte / refuse : la cible dite


@dataclass
class Effet:
    commande: str            # ce qui a été fait (journal, mesures)
    voix: str | None = None  # phrase que Dantekos dit (accusé ou erreur pour DanTek) ; None : rien à dire


def a_plat(texte: str) -> str:
    """« Redonne-moi l'argent ! » -> « redonne moi l argent » (minuscules, sans accents ni ponctuation)."""
    t = (texte or "").lower().replace("œ", "oe").replace("æ", "ae").replace("’", "'")
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def _colle(texte: str) -> str:
    return a_plat(texte).replace(" ", "")


def _candidats(noms: dict[str, list[str]]) -> dict[str, dict[str, int]]:
    """{clé: [nom, autres formes…]} -> {forme collée: {clé: priorité}} ; le nom (priorité 2) passe avant une forme (1)."""
    out: dict[str, dict[str, int]] = {}
    for cle, formes in noms.items():
        for i, forme in enumerate(formes):
            c = _colle(forme)
            if c:
                out.setdefault(c, {})
                out[c][cle] = max(out[c].get(cle, 0), 2 if i == 0 else 1)
    return out


def _trouver(mots: list[str], candidats: dict[str, dict[str, int]], toujours=frozenset()) -> str | None:
    """La clé que désignent ces mots ; None s'il n'y en a pas, ou s'il y en a deux possibles.
    toujours : clés dont le nom compte même s'il est fait de mots d'appel (« commandes »)."""
    trouves = []  # (sûr, porte un vrai mot, priorité, longueur, clé)
    for i in range(len(mots)):
        for j in range(i + 1, min(len(mots), i + FENETRE) + 1):
            colle = "".join(mots[i:j])
            for cle, priorite in candidats.get(colle, {}).items():
                sur = all(m in MOTS_APPEL for m in mots[:i] + mots[j:])
                vrai_mot = any(m not in MOTS_APPEL for m in mots[i:j]) or (priorite == 2 and cle in toujours)
                trouves.append((sur, vrai_mot, priorite, len(colle), cle))
    surs = [t for t in trouves if t[0]]
    if surs:
        meilleur = max(surs)
        cles = {t[4] for t in surs if t[:4] == meilleur[:4]}
        if len(cles) == 1:
            return meilleur[4]
        LOGGER.info("Touche des commandes : plusieurs commandes possibles (%s)", ", ".join(sorted(cles)))
        return None
    # phrase libre : une seule commande citée (noms d'au moins 4 lettres, pas seulement des mots d'appel)
    cles = {t[4] for t in trouves if t[1] and t[3] >= 4}
    if len(cles) == 1:
        return cles.pop()
    if cles:
        LOGGER.info("Touche des commandes : plusieurs commandes possibles (%s)", ", ".join(sorted(cles)))
        return None
    # faute de transcription : le cœur de la phrase (sans les mots d'appel autour) ressemble à un nom
    debut = next((k for k, m in enumerate(mots) if m not in MOTS_APPEL), None)
    if debut is None:
        return None
    fin = max(k for k, m in enumerate(mots) if m not in MOTS_APPEL) + 1
    coeur = "".join(mots[debut:fin])
    if len(coeur) < TOLERANCE_MIN:
        return None
    scores: dict[str, float] = {}
    for colle, cles_forme in candidats.items():
        if len(colle) >= TOLERANCE_MIN:
            r = difflib.SequenceMatcher(None, coeur, colle).ratio()
            for cle in cles_forme:
                scores[cle] = max(scores.get(cle, 0.0), r)
    classes = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    if not classes or classes[0][1] < TOLERANCE:
        return None
    if len(classes) > 1 and classes[1][1] >= classes[0][1] - 0.05:
        LOGGER.info("Touche des commandes : « %s » ressemble à plusieurs commandes", coeur)
        return None
    return classes[0][0]


def _apres_mot_cle(texte: str, regex: re.Pattern) -> re.Match | None:
    """Le mot-clé (« correction », « accepte »…) s'il ouvre la phrase : seuls des mots d'appel le précèdent."""
    m = regex.search(texte or "")
    if m is None or not all(w in MOTS_AVANT for w in a_plat(texte[:m.start()]).split()):
        return None
    return m


def reconnaitre(texte: str, actives=()) -> Demande | None:
    """Phrase dite avec la touche des commandes -> la commande demandée (None : rien de reconnu).
    actives : noms des commandes des viewers actives."""
    if (m := _apres_mot_cle(texte, RE_CORRECTION)) is not None:
        reste = RE_DEBUT_CORRECTION.sub("", texte[m.end():], count=1)
        return Demande("correction", " ".join(reste.split()))
    if (m := _apres_mot_cle(texte, RE_VALIDATION)) is not None:
        return Demande("accepte" if m.group("oui") else "refuse", " ".join(texte[m.end():].split()).strip(" .,;:!?"))
    noms = {cle: [cle] + formes for cle, formes in FORMES.items()}
    for nom in actives:
        noms.setdefault(f"perso:{nom}", [nom])
    cle = _trouver(a_plat(texte).split(), _candidats(noms), toujours=frozenset(FORMES))
    if cle is None:
        return None
    if cle.startswith("perso:"):
        return Demande("perso", cle.split(":", 1)[1])
    return Demande(cle)


def viser(argument: str, attente: list[dict]) -> str | None:
    """« capitaine », « la commande de Capitaine_Pixel » -> nom de la commande en attente visée (None : aucune / doute)."""
    noms = {}
    for c in attente:
        noms[c["nom"]] = [c["nom"]] + ([c["createur"]] if c.get("createur") else [])
    return _trouver(a_plat(argument).split(), _candidats(noms))


def _liste_dite(noms: list[str]) -> str:
    noms = [n.replace("_", " ") for n in noms]
    return noms[0] if len(noms) == 1 else ", ".join(noms[:-1]) + " et " + noms[-1]


def _owner(bot) -> str:
    return str(bot.config.owner_id)


def nom_streamer(bot) -> str:
    lire = getattr(getattr(bot, "storage", None), "display_name", None)
    return (lire(_owner(bot)) if lire is not None else None) or "DanTek"


def _commandes_perso(bot, toutes: bool = False) -> list[dict]:
    lire = getattr(getattr(bot, "storage", None), "liste_commandes", None)
    if lire is None or getattr(bot, "commandes_perso", None) is None:
        return []
    try:
        return lire(toutes=toutes)
    except Exception as exc:
        LOGGER.warning("Touche des commandes : commandes des viewers illisibles (%s)", exc)
        return []


async def _texte_du_chat(bot, chat, d: Demande) -> str | None:
    """Le message que la commande du chat aurait écrit (mêmes textes que modules/commands.py)."""
    if d.commande == "perso":
        perso = getattr(bot, "commandes_perso", None)
        return perso.reponse("!" + d.argument, _owner(bot), nom_streamer(bot), {"broadcaster"}) if perso else None
    if d.commande in ("discord", "love", "redonnelargent"):
        from dantek_bot_twitch.modules.commands import TEXTES_FIXES
        return TEXTES_FIXES[d.commande]
    if d.commande == "planning":
        return chat.texte_planning()
    if d.commande == "commandes":
        return chat.texte_commandes()
    if d.commande == "raid":
        return await chat.texte_raid()
    return None


def _corriger(bot, texte: str) -> str:
    """« correction … » : même enregistrement que !correction (la dernière réponse de l'IA, 10 min) ; phrase dite."""
    chat = getattr(bot, "commandes", None)
    if chat is None:
        return "Je ne peux pas enregistrer de correction pour l'instant."
    dernier = chat._storage_call("dernier_ia_echange", None, _owner(bot))
    if dernier is None:
        return "Je ne retrouve pas de réponse récente à corriger."
    if not texte:
        return "Dis la bonne réponse juste après « correction »."
    nom = nom_streamer(bot)
    reponse = chat._corriger(dernier, SimpleNamespace(id=_owner(bot), name=nom, display_name=nom), {"broadcaster"},
                             nom, texte)
    return (reponse[0].upper() + reponse[1:]) if reponse else "Je n'ai pas pu enregistrer la correction."


async def _valider(bot, accepter: bool, argument: str) -> Effet:
    """« accepte capitaine » / « refuse … » : comme !accepte / !refuse ; « accepte » seul : liste dite par Dantekos."""
    commande = "accepte" if accepter else "refuse"
    perso = getattr(bot, "commandes_perso", None)
    if perso is None:
        return Effet(commande, "Les commandes des viewers ne sont pas activées.")
    attente = [c for c in _commandes_perso(bot, toutes=True) if c.get("statut") == "attente"]
    if not attente:
        return Effet(commande, "Aucune commande en attente.")
    nom = viser(argument, attente)
    if nom is None:
        liste = _liste_dite([c["nom"] for c in attente])
        en_attente = ("Une commande en attente : " if len(attente) == 1 else "Commandes en attente : ") + liste + "."
        if not [w for w in a_plat(argument).split() if w not in MOTS_APPEL]:
            return Effet(commande, en_attente)
        return Effet(commande, f"Je ne trouve pas « {argument} ». {en_attente}")
    erreur = await (perso.accepter(nom) if accepter else perso.refuser(nom))
    if erreur:
        return Effet(f"{commande} {nom}", (erreur[0].upper() + erreur[1:]).replace("!", "") + ".")
    return Effet(f"{commande} {nom}")  # le viewer est prévenu dans le chat par modules/commandes_perso.py


async def executer(bot, d: Demande) -> Effet:
    if d.commande == "correction":
        return Effet("correction", _corriger(bot, d.argument))
    if d.commande in ("accepte", "refuse"):
        return await _valider(bot, d.commande == "accepte", d.argument)
    nom = f"!{d.argument}" if d.commande == "perso" else f"!{d.commande}"
    chat = getattr(bot, "commandes", None)
    if chat is None:
        return Effet(nom, "Je n'arrive pas à écrire dans le chat.")
    texte = await _texte_du_chat(bot, chat, d)
    if not texte:
        return Effet(nom, f"La commande {nom[1:].replace('_', ' ')} n'est plus disponible.")
    if not await chat._send_bot_message(texte, _owner(bot)):
        return Effet(nom, "Je n'arrive pas à écrire dans le chat.")
    return Effet(nom)


async def traiter(bot, texte: str) -> Effet | None:
    """Phrase de la touche des commandes (hors sondages) : la commande est faite ; None si rien n'est reconnu."""
    actives = [c["nom"] for c in _commandes_perso(bot)]
    d = reconnaitre(texte, actives)
    if d is None:
        return None
    try:
        effet = await executer(bot, d)
    except Exception as exc:
        LOGGER.exception("Touche des commandes : « %s » en erreur (%s)", texte, exc)
        effet = Effet(d.commande, "La commande a échoué.")
    LOGGER.info("Touche des commandes : « %s » -> %s%s", texte, effet.commande,
                f" (Dantekos : « {effet.voix} »)" if effet.voix else "")
    return effet
