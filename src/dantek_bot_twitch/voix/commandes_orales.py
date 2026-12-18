"""Touche des commandes (Alt+C, 06/12) : toutes les commandes du chat marchent à la voix, sans IA.

La phrase entendue (STT) est comparée aux commandes du bot ; elle ne part jamais à l'IA.
  « discord », « love », « redonne l'argent », « planning », « les commandes », « raid »
        -> le même message que la commande du chat (!discord…), écrit dans le chat
  le nom d'une commande de viewer (« capitaine », « la commande capitaine » pour !capitaine)
        -> son texte dans le chat (le streamer n'a pas de délai)
  « correction : <la bonne réponse> » (ou « corrige… », « la bonne réponse c'est… »)
        -> corrige la dernière réponse de l'IA (10 min), Dantekos dit « Noté : <la bonne réponse>. »
  « accepte capitaine », « refuse la commande de <viewer> »
        -> valide ou refuse une commande de viewer en attente (le viewer est prévenu dans le chat comme d'habitude)
  « accepte » seul, « commandes en attente » -> Dantekos dit celles qui attendent
  « sondage : … », « fin du sondage », « annule le sondage » -> modules/sondage.py, vu avant (voix/oral.py)
Ce qui est pour les viewers part dans le chat ; ce qui est pour DanTek (accusé, erreur, liste d'attente, erreur de
lecture de !raid) est dit par Dantekos. Jamais les deux (pas de doublon entre le chat et la voix).

Dans le doute, rien n'est fait et Dantekos dit qu'il n'a pas compris :
  - négation ou contre-ordre (« pas le Discord », « annule le raid », « accepte, euh non, refuse… ») ;
  - deux commandes dans la même phrase (« Discord et planning ») ;
  - accepte / refuse : la cible doit être le nom exact d'une commande en attente ou le pseudo de son créateur, sans
    autre mot que des mots d'appel (sinon rien n'est fait et Dantekos dit la liste d'attente).

Reconnaissance : la phrase est mise à plat (minuscules, sans accents ni ponctuation), puis on y cherche le nom d'une
commande ou une de ses formes parlées (FORMES), mots collés compris (« redonne l'argent » = redonnelargent, « G G » =
gg). Si tout le reste n'est que des mots d'appel (« Dantekos », « envoie », « la commande », « dans le chat »,
« s'il te plaît »…), c'est sûr. Une phrase libre n'est acceptée que pour une commande du bot citée par son nom
(« c'est quoi le planning de la semaine ? ») ou par une forme de plusieurs mots (« c'est quand le prochain live ? »).
Sans rien de tel, petite tolérance aux fautes de transcription sur les noms d'au moins 5 lettres (« plannin »,
« capitain »). Une commande de viewer dont le nom est un mot d'appel (!merci, !go, !lien…) ne marche pas à la voix.
"""

import difflib
import logging
import re
import unicodedata
from dataclasses import dataclass
from types import SimpleNamespace
from typing import NamedTuple

LOGGER = logging.getLogger("Oral")

_ARGENT = [f"{verbe} {qui}l argent" for verbe in ("redonne", "redonnez", "redonner", "rends", "rend", "rendez", "rendre")
           for qui in ("", "moi ", "nous ", "lui ", "leur ")]
_LIVES = ("live", "lives", "stream", "streams")
_PROCHAIN = [f"{p} {s}" for p in ("prochain", "prochains", "prochaine") for s in _LIVES]
_HORAIRES = [f"{h} {d} {s}" for h in ("horaire", "horaires") for d in ("du", "des") for s in _LIVES]

# Commandes du bot (le nom est toujours reconnu) et leurs autres formes parlées, mises à plat (voir a_plat).
# Une nouvelle commande du chat s'ajoute ici et dans RESERVEES (modules/commandes_perso.py).
FORMES = {
    "discord": ["discorde", "discords", "disco", "serveur discord"],
    "love": ["lov"],
    "redonnelargent": _ARGENT,
    "planning": ["plannings", "planing", "programme", "programmes", "horaire", "horaires", "emploi du temps"]
                + _PROCHAIN + _HORAIRES,
    "commandes": ["liste des commandes", "liste de commandes"],
    "raid": ["raids", "raide", "red", "rede", "qui est en live", "qui est en ligne", "chaines en live",
             "streamers en live"],
    # « lance la pub » (13/12) : jamais dans une phrase libre (« la pub tombe quand ? » ne lance rien)
    # 17/12 : « Pub » seul transcrit « Poubelle. » quatre fois de suite → « poubelle » vaut « pub » quand rien d'autre
    # n'est dit (pas de phrase libre : « vide la poubelle » ne lance rien)
    "pub": ["pubs", "publicite", "publicites", "pub maintenant", "la pub maintenant", "poubelle", "poubelles",
            "la poubelle"],
}
SANS_PHRASE_LIBRE = {"pub"}
# Mots qui peuvent entourer une commande sans rien changer (« Dantekos, envoie le lien du Discord dans le chat stp »)
MOTS_APPEL = set("""
dantekos dantecos dantekoss dantecoss dantekosse dantekhos dantechos dantek dante kos cos cosse os
tekia tékia tekiya tékiya tekya tequia téquia tequila tékila tekila tikia tek tec ia
eh he hey ho oh ok okay bon alors allez hop go vas y euh heu hum ben bah hein bref
tu vous peux pouvez pourrais peut est ce que qu je j veux voudrais elle
lance lancer lances fais fait faire affiche afficher envoie envoies envoyer envoi mets met mettre donne donner
montre montrer balance balancer ecris ecrire poste poster tape taper colle coller dis dire rappelle rappeler
moi nous leur lui la le les l un une des du de d au aux a en
commande commandes point exclamation lien liens adresse
dans sur pour chat tchat viewer viewers
s il te plait stp svp merci please
""".split())
# Négations et contre-ordres : la phrase ne déclenche rien (« pas le Discord », « annule le raid »)
NEGATIONS = set("""
pas ne n non nan jamais plus sauf sans
annule annuler annulez arrete arreter arretez stop stoppe stopper
supprime supprimer supprimez desactive desactiver desactivez retire retirer retirez efface effacer effacez
enleve enlever enlevez oublie oublier oubliez laisse laisser laissez prolonge prolonger prolongez
attends attend attendez
""".split())
# Négations au sens strict : placées avant « sondage », la phrase ne va pas aux sondages (« annule pas le sondage »)
NEGATIONS_PURES = {"pas", "ne", "n", "non", "nan", "jamais", "plus"}
# Mots qui peuvent précéder « accepte » / « refuse », puis « correction »
MOTS_AVANT_VALIDATION = MOTS_APPEL | {"ai", "c", "faut", "on"}
MOTS_AVANT_CORRECTION = MOTS_AVANT_VALIDATION | {"petite", "nouvelle", "voici", "voila", "non", "mais", "attention",
                                                 "erreur"}
# Mots qui peuvent entourer la cible d'un accepte / refuse (« celle de Capitaine_Pixel »)
MOTS_VISEE = MOTS_APPEL | {"celle", "celui", "ci", "attente", "proposee", "propose", "creee", "cree", "par"}
# Après « correction », ce qui n'est pas une réponse : rien n'est enregistré (« correction acceptée », « c'est faux »)
SANS_REPONSE = MOTS_APPEL | {"acceptee", "accepte", "acceptees", "validee", "valide", "refusee", "refuse", "ok",
                             "okay", "faux", "fausse", "bien", "bon", "bonne", "merci", "laisse", "tomber", "annule",
                             "annulee", "rien", "voila", "ta", "cette", "reponse", "derniere", "corrige", "corrigee",
                             "correction"}
MOTS_ATTENTE = {"attente", "attendent"}
FENETRE = 6            # une commande tient en 6 mots au plus (« redonne moi l argent »)
LIBRE_MIN = 4          # dans une phrase libre, le nom d'une commande du bot fait au moins 4 lettres
TOLERANCE = 0.88       # ressemblance minimale (difflib) pour une faute de transcription…
TOLERANCE_MIN = 5      # … seulement sur les noms d'au moins 5 lettres…
ECART = 0.05           # … et loin devant le deuxième

_C_EST = r"(?:(?:c['’]\s*|c\s+)?(?:est|[ée]tait|serait)|ces)\b"  # « ces » : « c'est » mal transcrit
# « bonne réponse » ne compte que suivi de « : » ou de « c'est » (« bonne réponse Pseudo_Test ! » est une félicitation)
RE_CORRECTION = re.compile(r"\b(?:(?:corrections?|corrig(?:e|é|ée|er|ez|es))\b|"
                           rf"(?:la\s+)?bonne\s+r[ée]ponse\b(?=\s*(?::|,?\s*{_C_EST})))", re.IGNORECASE)
# « correction : ta réponse, la bonne réponse c'est … » -> « … »
RE_DEBUT_CORRECTION = re.compile(
    r"^[\W_]*(?:(?:corrections?|corrig\w*)\b[\W_]*)*(?:toi\b[\W_]*)?"
    r"(?:(?:ta|la|cette)\s+(?:derni[èe]re\s+)?r[ée]ponse\b[\W_]*)?"
    rf"(?:(?:la\s+)?bonne\s+r[ée]ponse\b[\W_]*)?(?:{_C_EST}[\W_]*)?", re.IGNORECASE)
RE_COMMANDE = re.compile(r"(?:(?:la|les|une|des|ma|ta|sa|cette)\s+)?commandes?\b")
RE_VALIDATION = re.compile(r"\b(?:(?P<oui>accept(?:e|é|ée|er|es|ez)?|valid(?:e|é|ée|er|es|ez))|"
                           r"(?P<non>refus(?:e|é|ée|er|es|ez)|rejet(?:te|tes|tez|er|é|ée)|d[ée]clin(?:e|é|er|ez)))\b",
                           re.IGNORECASE)


@dataclass
class Demande:
    commande: str        # discord, love, redonnelargent, planning, commandes, raid, perso, correction, accepte, refuse,
                         # attente
    argument: str = ""   # perso : nom de la commande ; correction : la bonne réponse ; accepte / refuse : la cible dite


@dataclass
class Effet:
    commande: str            # ce qui a été fait (journal, mesures)
    voix: str | None = None  # phrase que Dantekos dit (accusé ou erreur pour DanTek) ; None : rien à dire


class _Trouve(NamedTuple):
    debut: int          # mots[debut:fin] désignent la commande cle
    fin: int
    cle: str
    priorite: int       # 2 : son nom ; 1 : une autre forme parlée
    plusieurs: bool     # forme de plusieurs mots (« prochain live »)


def a_plat(texte: str) -> str:
    """« Redonne-moi l'argent ! » -> « redonne moi l argent » (minuscules, sans accents ni ponctuation)."""
    t = (texte or "").lower().replace("œ", "oe").replace("æ", "ae").replace("’", "'")
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def _colle(texte: str) -> str:
    return a_plat(texte).replace(" ", "")


def _candidats(noms: dict[str, list[str]]) -> dict[str, dict[str, tuple[int, bool]]]:
    """{clé: [nom, autres formes…]} -> {forme collée: {clé: (priorité, forme de plusieurs mots)}} ;
    le nom (priorité 2) passe avant une autre forme (1)."""
    out: dict[str, dict[str, tuple[int, bool]]] = {}
    for cle, formes in noms.items():
        for i, forme in enumerate(formes):
            c = _colle(forme)
            if not c:
                continue
            priorite, plusieurs = (2, False) if i == 0 else (1, " " in a_plat(forme))
            p, m = out.setdefault(c, {}).get(cle, (0, False))
            out[c][cle] = (max(p, priorite), m or plusieurs)
    return out


def _trouver(mots: list[str], candidats, libres=frozenset()) -> str | None:
    """La clé que désignent ces mots ; None s'il n'y en a pas, s'il y en a deux, ou dans le doute.
    libres : clés acceptées aussi dans une phrase libre (les commandes du bot), citées par leur nom ou par une forme
    de plusieurs mots ; leur nom compte même s'il n'est fait que de mots d'appel (« commandes »)."""
    trouves = [_Trouve(i, j, cle, priorite, plusieurs)
               for i in range(len(mots)) for j in range(i + 1, min(len(mots), i + FENETRE) + 1)
               for cle, (priorite, plusieurs) in candidats.get("".join(mots[i:j]), {}).items()]

    def englobe(u: _Trouve, t: _Trouve) -> bool:  # « prochain live » englobe « live » (vrai mot en plus)
        return (u.debut <= t.debut and t.fin <= u.fin and u.fin - u.debut > t.fin - t.debut
                and any(mots[k] not in MOTS_APPEL for k in range(u.debut, u.fin) if not t.debut <= k < t.fin))

    def faible(t: _Trouve) -> bool:  # rien que des mots d'appel (« commandes », une commande de viewer « merci »)
        return all(m in MOTS_APPEL for m in mots[t.debut:t.fin])

    trouves = [t for t in trouves if not any(englobe(u, t) for u in trouves)]
    reels = [t for t in trouves if not faible(t) or (t.priorite == 2 and t.cle in libres)]
    forts = [t for t in reels if not faible(t)]
    if any(t.cle not in libres for t in forts):
        reels = forts  # « commandes capitaine » : « commandes » n'est qu'un mot d'appel devant une commande de viewer
    if not reels:
        return _ressemble(mots, candidats)
    # un même passage peut désigner plusieurs commandes (« disco ») : le nom passe avant une forme ; à égalité, doute
    retenus = []
    for passage in sorted({(t.debut, t.fin) for t in reels}):
        ici = [t for t in reels if (t.debut, t.fin) == passage]
        haut = max(t.priorite for t in ici)
        cles = {t.cle for t in ici if t.priorite == haut}
        if len(cles) > 1:
            LOGGER.info("Touche des commandes : « %s » désigne plusieurs commandes (%s)",
                        " ".join(mots[passage[0]:passage[1]]), ", ".join(sorted(cles)))
            return None
        retenus += [t for t in ici if t.priorite == haut]
    cles = {t.cle for t in retenus}
    if len(cles) > 1:
        LOGGER.info("Touche des commandes : plusieurs commandes dans la phrase (%s)", ", ".join(sorted(cles)))
        return None
    cle = cles.pop()
    couverts = {k for t in retenus for k in range(t.debut, t.fin)}
    if all(m in MOTS_APPEL for k, m in enumerate(mots) if k not in couverts):
        return cle  # sûr : le reste n'est que des mots d'appel
    # phrase libre : seulement une commande du bot, citée par son nom ou par une forme de plusieurs mots
    if cle in libres and any(t.plusieurs or (t.priorite == 2 and len("".join(mots[t.debut:t.fin])) >= LIBRE_MIN)
                             for t in retenus):
        return cle
    return None


def _ressemble(mots: list[str], candidats) -> str | None:
    """Faute de transcription : le cœur de la phrase (sans les mots d'appel autour) ressemble au nom d'une commande."""
    utiles = [k for k, m in enumerate(mots) if m not in MOTS_APPEL]
    if not utiles:
        return None
    coeur = "".join(mots[utiles[0]:utiles[-1] + 1])
    if len(coeur) < TOLERANCE_MIN:
        return None
    scores: dict[str, float] = {}
    for colle, cles in candidats.items():
        if len(colle) < TOLERANCE_MIN:
            continue
        r = difflib.SequenceMatcher(None, coeur, colle).ratio()
        for cle, (priorite, _) in cles.items():
            if priorite == 2:
                scores[cle] = max(scores.get(cle, 0.0), r)
    classes = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    if not classes or classes[0][1] < TOLERANCE:
        return None
    if len(classes) > 1 and classes[1][1] >= classes[0][1] - ECART:
        LOGGER.info("Touche des commandes : « %s » ressemble à plusieurs commandes", coeur)
        return None
    return classes[0][0]


def _apres_mot_cle(texte: str, regex: re.Pattern, avant: set[str]) -> re.Match | None:
    """Le mot-clé (« correction », « accepte »…) s'il ouvre la phrase : seuls des mots de « avant » le précèdent."""
    m = regex.search(texte or "")
    if m is None or not all(w in avant for w in a_plat(texte[:m.start()]).split()):
        return None
    return m


def est_correction(texte: str) -> bool:
    """« Correction : … », « la bonne réponse c'est … » en tête (modules/sondage.py : ce n'est pas un sondage)."""
    return _apres_mot_cle(texte, RE_CORRECTION, MOTS_AVANT_CORRECTION) is not None


def hors_sondage(texte: str) -> bool:
    """Phrase qui ne doit pas aller aux sondages (voix/oral.py les essaie avant les autres commandes) : correction ou
    accepte / refuse en tête, ou négation avant « sondage » (« annule pas le sondage », « ne lance pas de sondage »)."""
    if (est_correction(texte)
            or _apres_mot_cle(texte, RE_VALIDATION, MOTS_AVANT_VALIDATION) is not None):
        return True
    mots = a_plat(texte).split()
    i = next((k for k, m in enumerate(mots) if m.startswith("sondage")), None)
    return i is not None and bool(NEGATIONS_PURES & set(mots[:i]))


def _correction(reste: str) -> Demande | None:
    """Ce qui suit « correction » : la bonne réponse ; "" si ce n'en est pas une (Dantekos la redemande)."""
    reste = RE_DEBUT_CORRECTION.sub("", reste, count=1)
    avant, deux_points, apres = reste.partition(":")
    if deux_points and "reponse" in a_plat(avant).split():  # « … de la réponse de Pseudo_Test : c'est Canberra »
        reste = RE_DEBUT_CORRECTION.sub("", apres, count=1)
    plat = a_plat(reste)
    if RE_COMMANDE.match(plat):
        return None  # « corrige la commande capitaine » : pas une réponse de l'IA
    if all(w in SANS_REPONSE for w in plat.split()):
        return Demande("correction", "")
    return Demande("correction", " ".join(reste.split()))


def reconnaitre(texte: str, actives=()) -> Demande | None:
    """Phrase dite avec la touche des commandes -> la commande demandée (None : rien de reconnu, ou dans le doute).
    actives : noms des commandes des viewers actives."""
    texte = texte or ""
    if (m := _apres_mot_cle(texte, RE_CORRECTION, MOTS_AVANT_CORRECTION)) is not None:
        return _correction(texte[m.end():])
    mots = a_plat(texte).split()
    if MOTS_ATTENTE & set(mots):
        return Demande("attente")
    if (m := _apres_mot_cle(texte, RE_VALIDATION, MOTS_AVANT_VALIDATION)) is not None:
        reste = texte[m.end():]
        if NEGATIONS & set(a_plat(reste).split()) or RE_VALIDATION.search(reste) or RE_CORRECTION.search(reste):
            LOGGER.info("Touche des commandes : « %s » : négation ou contre-ordre, rien n'est fait", texte)
            return None
        return Demande("accepte" if m.group("oui") else "refuse", " ".join(reste.split()).strip(" .,;:!?"))
    if NEGATIONS & set(mots) or RE_VALIDATION.search(texte) or RE_CORRECTION.search(texte):
        LOGGER.info("Touche des commandes : « %s » : négation ou contre-ordre, rien n'est fait", texte)
        return None
    noms = {cle: [cle] + formes for cle, formes in FORMES.items()}
    for nom in actives:
        noms.setdefault(f"perso:{nom}", [nom])
    cle = _trouver(mots, _candidats(noms), libres=frozenset(FORMES) - SANS_PHRASE_LIBRE)
    if cle is None:
        return None
    if cle.startswith("perso:"):
        return Demande("perso", cle.split(":", 1)[1])
    return Demande(cle)


def viser(argument: str, attente: list[dict]) -> str | None:
    """« capitaine », « la commande de Capitaine_Pixel » -> nom de la commande en attente visée.
    Nom exact de la commande ou pseudo exact de son créateur, sans tolérance aux fautes, et rien d'autre que des
    mots d'appel autour ; None sinon (aucune, deux, ou un mot de trop : « refuse poulet », « la première »)."""
    mots = a_plat(argument).split()
    formes: dict[str, set[str]] = {}
    for c in attente:
        for f in (c["nom"], c.get("createur") or ""):
            if k := _colle(f):
                formes.setdefault(k, set()).add(c["nom"])
    couverts: dict[str, set[int]] = {}
    for i in range(len(mots)):
        for j in range(i + 1, min(len(mots), i + FENETRE) + 1):
            for nom in formes.get("".join(mots[i:j]), ()):
                couverts.setdefault(nom, set()).update(range(i, j))
    if len(couverts) != 1:
        return None
    nom, places = couverts.popitem()
    if any(m not in MOTS_VISEE for k, m in enumerate(mots) if k not in places):
        return None
    return nom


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


def _en_attente(bot) -> list[dict]:
    return [c for c in _commandes_perso(bot, toutes=True) if c.get("statut") == "attente"]


def _phrase_attente(attente: list[dict]) -> str:
    liste = _liste_dite([c["nom"] for c in attente])
    return ("Une commande en attente : " if len(attente) == 1 else "Commandes en attente : ") + liste + "."


def _dire_attente(bot) -> str:
    """« commandes en attente » : ce que Dantekos dit (rien dans le chat)."""
    if getattr(bot, "commandes_perso", None) is None:
        return "Les commandes des viewers ne sont pas activées."
    attente = _en_attente(bot)
    return _phrase_attente(attente) if attente else "Aucune commande en attente."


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


def _erreurs_raid() -> set[str]:
    """Réponses de !raid qui sont des erreurs pour DanTek (jeton, droit Twitch) : dites, pas écrites dans le chat."""
    from dantek_bot_twitch.modules import raid
    from dantek_bot_twitch.modules.commands import RAID_INDISPONIBLE
    return {raid.ERREUR_LECTURE, RAID_INDISPONIBLE}


def _corriger(bot, texte: str) -> str:
    """« correction … » : même enregistrement que !correction (la dernière réponse de l'IA, 10 min) ; phrase dite."""
    from dantek_bot_twitch.modules.commands import CORRECTION_NOTEE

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
    if reponse == CORRECTION_NOTEE:
        dit = texte.strip().rstrip(" .,;:!?…")
        return f"Noté : {dit}." if 0 < len(dit) <= 80 else "Noté, merci !"
    return (reponse[0].upper() + reponse[1:]) if reponse else "Je n'ai pas pu enregistrer la correction."


async def _valider(bot, accepter: bool, argument: str) -> Effet:
    """« accepte capitaine » / « refuse … » : comme !accepte / !refuse ; « accepte » seul : liste dite par Dantekos."""
    commande = "accepte" if accepter else "refuse"
    perso = getattr(bot, "commandes_perso", None)
    if perso is None:
        return Effet(commande, "Les commandes des viewers ne sont pas activées.")
    attente = _en_attente(bot)
    if not attente:
        return Effet(commande, "Aucune commande en attente.")
    nom = viser(argument, attente)
    if nom is None:
        en_attente = _phrase_attente(attente)
        if not [w for w in a_plat(argument).split() if w not in MOTS_VISEE]:
            return Effet(commande, en_attente)
        return Effet(commande, f"Je ne sais pas de quelle commande tu parles. {en_attente}")
    erreur = await (perso.accepter(nom) if accepter else perso.refuser(nom))
    if erreur:
        return Effet(f"{commande} {nom}", (erreur[0].upper() + erreur[1:]).replace("!", "") + ".")
    probleme = getattr(perso, "dernier_probleme", "")
    if isinstance(probleme, str) and probleme:  # fait, mais le viewer n'a pas été prévenu ou ses points pas rendus : c'est pour DanTek
        return Effet(f"{commande} {nom}", f"C'est fait, mais {probleme}.")
    return Effet(f"{commande} {nom}")  # le viewer est prévenu dans le chat par modules/commandes_perso.py


async def executer(bot, d: Demande) -> Effet:
    if d.commande == "correction":
        return Effet("correction", _corriger(bot, d.argument))
    if d.commande == "attente":
        return Effet("attente", _dire_attente(bot))
    if d.commande in ("accepte", "refuse"):
        return await _valider(bot, d.commande == "accepte", d.argument)
    if d.commande == "pub":   # les viewers sont prévenus dans le chat par modules/pubs.py ; un refus est dit à DanTek
        pubs = getattr(bot, "pubs", None)
        if pubs is None:
            return Effet("!pub", "Les pubs du bot sont coupées.")
        ok, phrase = await pubs.maintenant()
        return Effet("!pub", None if ok else phrase)
    nom = f"!{d.argument}" if d.commande == "perso" else f"!{d.commande}"
    chat = getattr(bot, "commandes", None)
    if chat is None:
        return Effet(nom, "Je n'arrive pas à écrire dans le chat.")
    texte = await _texte_du_chat(bot, chat, d)
    if not texte:
        return Effet(nom, f"La commande {nom[1:].replace('_', ' ')} n'est plus disponible.")
    if d.commande == "raid" and texte in _erreurs_raid():
        return Effet(nom, texte)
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
